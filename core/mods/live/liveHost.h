// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// The engine's view of the Tracker: the open project's sample instruments, its synths and its tempo
// (main loop), and where its notes go (tl::VoiceSink, audio interrupt).
//
// The engine sees a copy of the project's names, kinds and voices, so they change only between two of its calls,
// and it is told (pollProjectChanges). An instrument's volume (volumeStep) and the tempo are read from mtProject.

#ifndef MODS_LIVE_LIVEHOST_H_
#define MODS_LIVE_LIVEHOST_H_

#include "modsBuild.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstdint>

#include "livePlayer.h"
#include "mtStructs.h"
#include "runtime.h"
#include "server.h"

namespace mods
{
namespace live
{

class Host final : public tl::LiveHost, public tl::VoiceSink
{
  public:
    void init(); // main loop: reads mtProject

    // -- the project (main loop) --
    int instrumentCount() const override { return kSampleInstrumentsCount; }
    tc::InstrumentInfo instrument(int i) const override;
    uint8_t volumeStep(int i, float ratio) const override;
    int synthSlots() const override { return kSynthInstrumentsCount; }
    const char* synthName(int slot) const override; // nullptr: that synth has 0 voices
    const tl::SynthState& synth(int slot) const override;
    int patchCount() const override { return 0; }
    bool patch(int, const char*&, const char*&, int&) const override { return false; }
    void startLoad(int, int, int) override {} // never called: loadsSynths() is false
    bool loadsSynths() const override { return false; }
    int voicesPerSynth() const override { return kSynthMaxPartVoices; } // my-settings.h's MY_VOICES_PER_SYNTH
    // The project's tempo, within CE's 40 to 800 BPM. Returns the tempo in force.
    float setTempo(float bpm) override;
    bool externalClock() const override;
    bool liveOn() const override;
    int voiceTotal() const { return kSynthMaxVoices; } // my-settings.h's MY_TOTAL_VOICES

    // Every main-loop pass, on the main stack (it can call into Synth): true if the track mode, a synth
    // (voices, engine, patch) or an instrument (sample, name, play mode, slices) changed since the last call.
    bool pollProjectChanges(int& tracks, int& voiceTotal);

    // -- the notes (audio interrupt; stop() from the main loop too, with the interrupt masked by the engine) --
    // pattern N on track N: a sample on instrumentPlayer, a synth note as the sequencer sends it
    void start(const tl::NoteStart& n) override;
    void stop(bool synth, int target, uint32_t id) override;
    void muteBlock();   // before the engine's block: ends the synth notes of tracks that are muted now
    // Ends every live note at once, a sample's release too, and gives the sample tracks back as the song had
    // them. silence: the synths' release too (main loop only). Main loop, once the interrupt starts no more.
    void allNotesOff(bool silence = false);
    void pollFinished(tl::Runtime& rt); // main loop: the samples that played to their end by themselves
    void warnIgnored(tl::Server& server); // main loop: the controls that did nothing
    const SampleControls* startingControls() const { return starting; }

    // What pattern `slot` played last, for the screen (main loop): kNoSource, kFirstSample + the instrument, or
    // kFirstSynth + the synth.
    static constexpr uint8_t kNoSource = 0;
    static constexpr uint8_t kFirstSample = 1;
    static constexpr uint8_t kFirstSynth = kFirstSample + kSampleInstrumentsCount;
    uint8_t lastSource(int slot) const { return sources[slot]; }
    void forgetSources(); // main loop, while no note can start


  private:
    struct Instrument
    {
        uint8_t active;
        tc::InstrKind kind;
        uint8_t slices;
        char name[sizeof(strInstrument::sample.file_name) + 1];
    };
    struct SynthPart // what synths[] was made from
    {
        int voices;
        int type;
        char patch[sizeof(SynthPartSettings::patchName) + 1];
    };

    struct SynthNote
    {
        uint32_t id; // 0 = free
        uint8_t note;
        uint8_t slot;
        bool on; // sent, and its note-off isn't
    };
    static constexpr int kVoices = tl::VoicePool::kMaxPerTarget;

    void startSample(const tl::NoteStart& n);
    void startSynth(const tl::NoteStart& n);
    void endSynthNote(int part, SynthNote& n);
    void setSynthControls(int part, int slot, const tc::Entry& e); // the audio interrupt

    bool readInstruments(); // true if one changed
    bool readSynths();

    Instrument instruments[kSampleInstrumentsCount];
    SynthPart parts[kSynthInstrumentsCount];
    tl::SynthState synths[kSynthInstrumentsCount];
    int tracks;

    uint32_t sampleId[kSampleTracks]; // the live note on each, 0 = none
    bool sampleRefused[kSampleTracks]; // its player didn't start it (muted, or the instrument is gone)
    SampleTrack sampleTracks[kSampleTracks];
    const SampleControls* starting;
    SynthNote synthNotes[kSynthInstrumentsCount][kVoices];
    int synthNotesOn;                    // of them, those with `on`
    bool controlled[kSynthInstrumentsCount]; // a Live note set the part's controls (kFx1)
    volatile uint8_t sources[tc::kSlots]; // written by the interrupt, a byte a note
    uint32_t ignored[tc::kSlots];        // bits: tc::TMod, since the last warnIgnored()
};

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST

#endif /* MODS_LIVE_LIVEHOST_H_ */
