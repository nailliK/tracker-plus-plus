#ifndef CONFIG_CONFIG_H_
#define CONFIG_CONFIG_H_

#define DISABLE_GLOBAL_INTERRUPTS() __asm__ volatile("CPSID i" ::: "memory")
#define ENABLE_GLOBAL_INTERRUPTS()  __asm__ volatile("CPSIE i" ::: "memory")

#define DMAMEM            __attribute__((section(".dmabuffers"), used))
#define AUDIO_CORE_FLASH  __attribute__((section(".audio_flash_functions"), used))
#define AUDIO_CORE_RAM    __attribute__((section(".audio_ram_functions"), used))
#define OCRAM_BSS_SECTION __attribute__((section(".bss.$RAM3"), used))

static constexpr int kMaxFilesListLength = 256;
static constexpr int kMaxFilePathLen = 255;
static constexpr int kMaxFileNameLen = 80;

// !!! important: this value is supposed to be 0 if we do not include Synth
// if you need "independent" number of synth instruments use "kSynthInstrumentsCount" from
// mtStruth.h witch is always (3), this allows this constant to be used instead of the whole
// definition
#ifdef FEATURE_SYNTH
#include "../mods/modsBuild.h" // MT:
static constexpr int kSynthParts = MT_SYNTH_PARTS; // MT: CE has 3 (core/mods/moresynths.h)
#else
static constexpr int kSynthParts = 0;
#endif

static constexpr int kRedFrameWidth = 24;

static constexpr int kMidiChannelsPerPort = 16;
#if MT_HAS_MORESYNTHS // MT: CE has 8. No array has this size: the CPU and the engines' memory are the limit
#include "../../my-settings.h"
static constexpr int kSynthMaxVoices = MY_TOTAL_VOICES;
static constexpr int kSynthMaxPartVoices = MY_VOICES_PER_SYNTH;
static_assert(kSynthMaxPartVoices >= 1 && kSynthMaxPartVoices <= 8,
              "my-settings.h: MY_VOICES_PER_SYNTH must be 1 to 8"); // the synth library's kMaxInstrumentVoices
static_assert(kSynthMaxVoices >= 1 && kSynthMaxVoices <= 96, "my-settings.h: MY_TOTAL_VOICES must be 1 to 96");
#else
static constexpr int kSynthMaxPartVoices = 8;
static constexpr int kSynthMaxVoices = 8;
#endif
static constexpr int kSynthCCs = 8;
static constexpr int kSends = 2;

const char* const kWorkspaceFolder = "Workspace";

#endif /* CONFIG_CONFIG_H_ */
