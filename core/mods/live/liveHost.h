// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// The engine's view of the Tracker: the open project's sample instruments, its synths and its tempo
// (main loop), and where its notes go (tl::VoiceSink, audio interrupt).
//
// The engine sees a copy of the project's names, kinds and voices, never mtProject itself, so they change
// only between two of its calls, and it is told (pollProjectChanges).

#ifndef MODS_LIVE_LIVEHOST_H_
#define MODS_LIVE_LIVEHOST_H_

#include "modsBuild.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstdint>

#include "mtStructs.h"
#include "runtime.h"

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
    void startLoad(int, int, int) override {} // never called: Profile::loadSynths is false
    // The project's tempo, within CE's 40 to 800 BPM. Returns the tempo in force.
    float setTempo(float bpm) override;
    bool externalClock() const override;
    bool liveOn() const override;
    int voiceTotal() const { return kSynthMaxVoices; } // my-settings.h's MY_TOTAL_VOICES

    // Every main-loop pass, on the main stack (it can call into Synth): true if the track mode, a synth
    // (voices, engine, patch) or an instrument (sample, name, play mode, slices) changed since the last call.
    bool pollProjectChanges(int& tracks, int& voiceTotal);

    // -- the notes (audio interrupt): only counted until Live mode plays (LIVE_PLAN.md) --
    void start(const tl::NoteStart& n) override;
    void stop(bool synth, int target, uint32_t id) override;
    void dropped(int slot, char reason) override;
    void allNotesOff(); // every live note; main loop or interrupt

    struct Counts
    {
        uint32_t starts, stops, drops, allOffs;
    };
    Counts counts; // since init()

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

    bool readInstruments(); // true if one changed
    bool readSynths();

    Instrument instruments[kSampleInstrumentsCount];
    SynthPart parts[kSynthInstrumentsCount];
    tl::SynthState synths[kSynthInstrumentsCount];
    int tracks;
};

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST

#endif /* MODS_LIVE_LIVEHOST_H_ */
