#include "UsbOutput.h"
#include "Platform.h"

static int16_t audioUsbZeroBlock[AUDIO_BLOCK_SAMPLES] = {};

AUDIO_CORE_FLASH void UsbOutputStream::connectInputToUsbChannel(int source,
                                                                SourceChannel channel,
                                                                int usbChannel)
{
    assert(usbChannel < kUsbChannelsCount);
#ifdef PLATFORM_IMX
    int sourceIdx = SourceChannel::kChannelsCount * source + channel;
#else
    (void)source;
    int sourceIdx = channel;
#endif

    assert(sourceIdx < (kInputChannelsCount < 28 ? kInputChannelsCount : 28));

    usbChannelToInput[usbChannel] = sourceIdx;
}

AUDIO_CORE_RAM void UsbOutputStream::syncActive()
{
    const bool wantActive =
      (usbAudio != nullptr && usbAudio->isOutputActive()) && (numConnections > 0);
    if (wantActive == active)
        return;

    if (wantActive)
    {
        active = true;
    }
    else
    {
        DISABLE_GLOBAL_INTERRUPTS();
        active = false;
        for (int i = 0; i < kInputChannelsCount; i++)
        {
            audio_block_t* b = inputQueueArray[i];
            if (b != nullptr)
            {
                inputQueueArray[i] = nullptr;
                release(b);
            }
        }
        ENABLE_GLOBAL_INTERRUPTS();
    }
}

#if MT_SYNTH_PARTS > 3 // MT:
// One of the three synth pairs: the parts that share it summed, held at full scale, and sent. False:
// none of the sharing parts sent a block, so the channel goes out as CE's.
AUDIO_CORE_RAM bool UsbOutputStream::addSharedSynths(int channel, const audio_block_t* block)
{
    const int first = (channel - kFirstSynthUsbChannel) / 2;
    const int side = (channel - kFirstSynthUsbChannel) & 1;
    int32_t sum[AUDIO_BLOCK_SAMPLES];
    bool any = false;
    for (int part = first + kUsbSynths; part < kSynthParts; part += kUsbSynths)
    {
        audio_block_t* shared = receiveReadOnly(sharedSynthInput(part, side));
        if (shared == nullptr)
        {
            continue;
        }
        if (!any)
        {
            for (int i = 0; i < AUDIO_BLOCK_SAMPLES; i++)
            {
                sum[i] = block != nullptr ? block->data[i] : 0;
            }
            any = true;
        }
        for (int i = 0; i < AUDIO_BLOCK_SAMPLES; i++)
        {
            sum[i] += shared->data[i];
        }
        release(shared);
    }
    if (!any)
    {
        return false;
    }
    int16_t out[AUDIO_BLOCK_SAMPLES];
    for (int i = 0; i < AUDIO_BLOCK_SAMPLES; i++)
    {
        out[i] = static_cast<int16_t>(sum[i] > 32767 ? 32767 : (sum[i] < -32768 ? -32768 : sum[i]));
    }
    usbAudio->fillChannelData(out, AUDIO_BLOCK_SAMPLES, channel);
    return true;
}
#endif

AUDIO_CORE_RAM void UsbOutputStream::update()
{
    if (nullptr == usbAudio)
    {
        return;
    }

    for (int channel = 0; channel < kUsbChannelsCount; channel++)
    {
        audio_block_t* block = receiveReadOnly(usbChannelToInput[channel]);

#if MT_SYNTH_PARTS > 3 // MT: a synth pair with more than one part in it
        if (channel >= kFirstSynthUsbChannel && channel < kFirstSynthUsbChannel + 2 * kUsbSynths &&
            addSharedSynths(channel, block))
        {
            if (block != nullptr)
            {
                release(block);
            }
            continue;
        }
#endif
        if (block != nullptr)
        {
            usbAudio->fillChannelData(block->data, AUDIO_BLOCK_SAMPLES, channel);
            release(block);
        }
        else
        {
            usbAudio->fillChannelData((int16_t*)audioUsbZeroBlock, AUDIO_BLOCK_SAMPLES, channel);
        }
    }
}
