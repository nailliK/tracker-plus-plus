#ifndef LIBS_AUDIO_USBOUTPUT_H_
#define LIBS_AUDIO_USBOUTPUT_H_

#include "AudioStream.h"
#include <algorithm>
#include <vector>

class UsbOutputStream : public AudioStream
{
  protected:
#ifdef PLATFORM_IMX
    static constexpr int kUsbInputs = 28;
    // MT: then the synth parts past the third, each in with one of the first three (update)
    static constexpr int kInputChannelsCount = kUsbInputs + 2 * (kSynthParts > 3 ? kSynthParts - 3 : 0);
    static constexpr int kUsbChannelsCount = 28;
#else
    static constexpr int kInputChannelsCount = 2;
    static constexpr int kUsbChannelsCount = 2;
#endif
    static constexpr int kChannelDisconnected = -1;
    static constexpr int kUsbSynths = 3; // MT: all the 28 USB channels have room for
    audio_block_t* inputQueueArray[kInputChannelsCount];
    int usbChannelToInput[kUsbChannelsCount];

    static constexpr int kFirstSynthUsbChannel = 22; // after the master, the tracks, reverb and delay
    bool addSharedSynths(int channel, const audio_block_t* block);

  public:
    // MT: the input of a synth part past the third (side: 0 left, 1 right)
    static constexpr int sharedSynthInput(int part, int side) { return 28 + 2 * (part - kUsbSynths) + side; }

    enum AudioSource
    {
        kFirstTrack,
        kLastTrack = 7,
        kReverb,
        kDelay,
#ifdef FEATURE_SYNTH
        kFirstSynth,
        kLastSynth = kFirstSynth + kUsbSynths - 1,
#endif
        kMaster,

    };

    enum SourceChannel
    {
        kLeft,
        kRight,
        kChannelsCount
    };

    void connectInputToUsbChannel(int source, SourceChannel channel, int usbChannel);

    UsbOutputStream()
      : AudioStream(kInputChannelsCount, inputQueueArray)
    {
        std::fill(std::begin(usbChannelToInput), std::end(usbChannelToInput), kChannelDisconnected);
    }
    virtual void update(void);
    void syncActive();
};

#endif /* LIBS_AUDIO_USBOUTPUT_H_ */
