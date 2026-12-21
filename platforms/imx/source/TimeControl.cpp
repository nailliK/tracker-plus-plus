#include "TimeControl.h"
#include "clock_config.h"

#include "interruptsConfig.h"

volatile uint32_t msTicks;
volatile uint32_t cyclesTicks;
uint32_t syncTicks;

#define NEW_USEC_CALCULATION 1

void TimeControl::init()
{
    SysTick_Config(SystemCoreClock / 1000);

#if NEW_USEC_CALCULATION
    __NVIC_SetPriority(SysTick_IRQn, kTimeControlPriorityLevel);
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    cyclesTicks = DWT->CYCCNT;
    cpuCyclesInOneMs = 0xFFFFFFFF / (uint32_t)(SystemCoreClock / 1000000);
#endif
    cpuCyclesInOneUs = SystemCoreClock / 1000000;
}

uint32_t TimeControl::micros()
{
#if NEW_USEC_CALCULATION
    uint32_t smc, scc;
    do
    {
        __LDREXW(&syncTicks);
        smc = msTicks;
        scc = cyclesTicks;
    } while (__STREXW(1, &syncTicks));
    uint32_t cyccnt = DWT->CYCCNT;
    asm volatile("" : : : "memory");
    uint32_t ccdelta = cyccnt - scc;
    uint32_t frac = ((uint64_t)ccdelta * cpuCyclesInOneMs) >> 32;
    if (frac > 1000)
    {
        frac = 1000;
    }
    uint32_t usec = 1000 * smc + frac;
    return usec;
#else
    uint32_t count, current, istatus;

    __disable_irq();
    current = SysTick->VAL;
    count = msTicks;
    istatus = SCB->ICSR;
    __enable_irq();

    if ((istatus & SCB_ICSR_PENDSTSET_Msk) && current > 50)
    {
        count++;
    }
    current = ((SystemCoreClock / 1000) - 1) - current;

    return count * 1000 + current / (SystemCoreClock / 1000000);
#endif
}

uint32_t TimeControl::millis()
{
    volatile uint32_t ret = msTicks;
    return ret;
}

void TimeControl::delayMicroseconds(uint32_t usec)
{
    volatile uint32_t n = usec * 528;

    if (n == 0)
    {
        return;
    }

    __asm__ volatile("L_%=_delayMicroseconds:"
                     "\n\t"
                     "subs   %0, #1"
                     "\n\t"
                     "bne    L_%=_delayMicroseconds"
                     "\n"
                     : "+r"(n)
                     :);
}

void TimeControl::delay(uint32_t ms)
{
    uint32_t start = micros();

    if (ms > 0)
    {
        while (1)
        {
            while ((micros() - start) >= 1000)
            {
                ms--;
                if (ms == 0)
                {
                    return;
                }
                start += 1000;
            }
        }
    }
}

uint32_t TimeControl::clockCycles()
{
    return DWT->CYCCNT;
}

uint32_t millis()
{
    return timeControl.millis();
}

uint32_t micros()
{
    return timeControl.micros();
}

void delay(uint32_t valueMs)
{
    timeControl.delay(valueMs);
}

void delayMicroseconds(uint32_t valueUs)
{
    timeControl.delayMicroseconds(valueUs);
}

#ifdef MT_LOCKUP_RECORDER // MT: diagnostic builds: core/mods/lockupRecorder.cpp's side of the chip,
                          // and handlers that replace startup's, which spin for ever
#include "MIMXRT1051.h"

extern "C"
{
    void mtLockupFault(uint32_t kind, uint32_t* frame);

    uint32_t mtLockupCycles()
    {
        return DWT->CYCCNT;
    }

    uint32_t mtLockupAudioActive()
    {
        return NVIC_GetActive(DMA0_DMA16_IRQn);
    }

    uint32_t mtLockupAudioPending()
    {
        return NVIC_GetPendingIRQ(DMA0_DMA16_IRQn);
    }

    uint32_t mtLockupAudioDisableCount(); // interruptsControl.cpp
    uint32_t mtSaiTxFifoErrors();         // AudioHardware.cpp
    uint32_t mtSaiRxFifoErrors();

    // Main loop only: what the audio output's chain is doing (output_i2s.cpp: SAI1 transmits from eDMA
    // channel 0, whose interrupt is DMA0_DMA16, clocked by the audio PLL). Reads registers, no writes.
    void mtLockupAudioHardware(uint32_t* out)
    {
        constexpr uint32_t kChannel = 0;
        // A transfer moves the source every 45 us or so; 20,000 bus reads take far longer than that.
        // Counted, not timed, so it ends even where the cycle counter stands still (the emulator).
        const uint32_t saddr = DMA0->TCD[kChannel].SADDR;
        bool moved = false;
        for (uint32_t i = 0; i < 20000u && !moved; i++)
        {
            moved = DMA0->TCD[kChannel].SADDR != saddr;
        }
        out[0] = NVIC_GetEnableIRQ(DMA0_DMA16_IRQn);
        out[1] = NVIC_GetPendingIRQ(DMA0_DMA16_IRQn);
        out[2] = mtLockupAudioDisableCount();
        out[3] = (DMA0->ERQ >> kChannel) & 1u;
        out[4] = DMA0->ES;
        out[5] = DMA0->TCD[kChannel].CSR;
        out[6] = moved;
        out[7] = SAI1->TCSR;
        out[8] = CCM_ANALOG->PLL_AUDIO;
        // The input: SAI1 receives into eDMA channel 1 (input_i2s.cpp)
        constexpr uint32_t kRxChannel = 1;
        const uint32_t daddr = DMA0->TCD[kRxChannel].DADDR;
        bool rxMoved = false;
        for (uint32_t i = 0; i < 20000u && !rxMoved; i++)
        {
            rxMoved = DMA0->TCD[kRxChannel].DADDR != daddr;
        }
        out[9] = SAI1->RCSR;
        out[10] = (DMA0->ERQ >> kRxChannel) & 1u;
        out[11] = rxMoved;
        out[12] = mtSaiTxFifoErrors();
        out[13] = mtSaiRxFifoErrors();
    }

    // Whether the DMA keeps feeding the transmit FIFO. It waits out a refill first: with the FIFO just
    // emptied and the DMA request back on, the DMA fills it once even when the SAI has stopped, and diag9
    // took that for running (the unit, 2026-12-13). A refill takes microseconds; the wait, about a millisecond.
    static bool mtTxDmaMoves()
    {
        for (uint32_t i = 0; i < 20000u; i++)
        {
            (void)DMA0->TCD[0].SADDR;
        }
        const uint32_t saddr = DMA0->TCD[0].SADDR;
        for (uint32_t i = 0; i < 20000u; i++)
        {
            if (DMA0->TCD[0].SADDR != saddr)
            {
                return true;
            }
        }
        return false;
    }

    // Main loop only, once per start, recorder builds only. Does on purpose what the start-up race does
    // by accident, to check on the unit that a transmit FIFO error alone stops the audio, and that the
    // CE fix (SAI1_IRQHandler in AudioHardware.cpp) brings it back. Takes a few milliseconds; the
    // audio drops out for that long. out: see the recorder's FORCED STALL TEST line.
    void mtLockupForceSaiStall(uint32_t* out)
    {
        // Written as 0 these flags stay as they are: they clear only when written as 1.
        constexpr uint32_t kFlags = I2S_TCSR_WSF_MASK | I2S_TCSR_SEF_MASK | I2S_TCSR_FEF_MASK;
        const uint32_t running = SAI1->TCSR & ~kFlags; // TE, BCE, FEIE and FRDE, as it runs
        const uint32_t errorsBefore = mtSaiTxFifoErrors();
        for (uint32_t i = 0; i < 10; i++)
        {
            out[i] = 0;
        }
        out[0] = mtTxDmaMoves();
        if (!out[0])
        {
            return; // the audio isn't running: nothing to stop
        }
        // 1. Starve it: no DMA request and no error interrupt, until the FIFO runs dry (32 words,
        //    under half a millisecond). Counted, not timed.
        SAI1->TCSR = running & ~(I2S_TCSR_FEIE_MASK | I2S_TCSR_FRDE_MASK);
        bool error = false;
        for (uint32_t i = 0; i < 500000u && !error; i++)
        {
            error = (SAI1->TCSR & I2S_TCSR_FEF_MASK) != 0;
        }
        out[1] = error;
        // 2. The DMA request back on, as at the silent start: does the error alone keep the DMA still?
        SAI1->TCSR = running & ~I2S_TCSR_FEIE_MASK;
        out[2] = SAI1->TCSR;
        out[3] = mtTxDmaMoves();
        // 3. The fix's interrupt back on: it's taken at once if the error is still flagged.
        SAI1->TCSR = running;
        __DSB();
        __ISB();
        out[4] = mtTxDmaMoves();
        out[5] = SAI1->TCSR;
        out[6] = mtSaiTxFifoErrors() - errorsBefore;
        // 4. Still stopped: restart the transmitter, so this start doesn't stay silent.
        if (!out[4])
        {
            out[7] = 1;
            SAI1->TCSR = running & ~(I2S_TCSR_TE_MASK | I2S_TCSR_FEIE_MASK);
            for (uint32_t i = 0; i < 500000u && (SAI1->TCSR & I2S_TCSR_TE_MASK); i++)
            {
            }
            SAI1->TCSR = (running & ~(I2S_TCSR_TE_MASK | I2S_TCSR_FEIE_MASK)) | I2S_TCSR_FR_MASK | I2S_TCSR_FEF_MASK;
            SAI1->TCSR = running;
            out[8] = mtTxDmaMoves();
        }
        out[9] = SAI1->TCSR;
    }

    // A bus access with SNVS's clocks gated would fault, here of all places, so they're forced on.
    static inline void snvsClocksOn()
    {
        CCM->CCGR5 |= CCM_CCGR5_CG14_MASK | CCM_CCGR5_CG15_MASK;
    }

    uint32_t mtLockupSavedRead(uint32_t index)
    {
        snvsClocksOn();
        return SNVS->LPGPR[index];
    }

    void mtLockupSavedWrite(uint32_t index, uint32_t value)
    {
        snvsClocksOn();
        SNVS->LPGPR[index] = value;
    }

    void mtLockupFaultRegisters(uint32_t* out)
    {
        out[0] = SCB->CFSR;
        out[1] = SCB->HFSR;
        out[2] = SCB->BFAR;
        out[3] = SCB->MMFAR;
    }

    void mtLockupCleanAndReset()
    {
        SCB_CleanDCache();
        __NVIC_SystemReset();
        for (;;)
        {
            __asm volatile("nop");
        }
    }
}

#define MT_FAULT_HANDLER(name, kind)                                                                                   \
    extern "C" __attribute__((naked)) void name(void)                                                                  \
    {                                                                                                                  \
        __asm volatile("tst lr, #4\n"                                                                                  \
                       "ite eq\n"                                                                                      \
                       "mrseq r1, msp\n"                                                                               \
                       "mrsne r1, psp\n"                                                                               \
                       "movs r0, #" #kind "\n"                                                                         \
                       "b mtLockupFault\n");                                                                           \
    }

MT_FAULT_HANDLER(HardFault_Handler, 2)
MT_FAULT_HANDLER(MemManage_Handler, 3)
MT_FAULT_HANDLER(BusFault_Handler, 4)
MT_FAULT_HANDLER(UsageFault_Handler, 5)

extern "C"
{
    void mtLockupTick(uint32_t* frame);

    void timeControlTick(uint32_t* frame)
    {
        msTicks++;
        cyclesTicks = DWT->CYCCNT;
        mtLockupTick(frame);
    }

    // MT: the frame is on the PSP when the tick lands in Live mode's engine (core/mods/live/liveStack.h):
    // chosen by EXC_RETURN bit 2, as the fault handlers above do.
    __attribute__((naked)) void SysTick_Handler()
    {
        __asm volatile("tst lr, #4\n"
                       "ite eq\n"
                       "mrseq r0, msp\n"
                       "mrsne r0, psp\n"
                       "b timeControlTick\n");
    }
}
#else
extern "C"
{
    void SysTick_Handler()
    {
        msTicks++;
        cyclesTicks = DWT->CYCCNT;
    }
}
#endif
