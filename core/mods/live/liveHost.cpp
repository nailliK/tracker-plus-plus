// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)

#include "liveHost.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstdio>
#include <cstring>

#include "Synth.h"
#include "ampLogarythmicValues.h"
#include "fileManager.h"
#include "live.h"
#include "mapping.h"
#include "mtSequencer.h"

namespace mods
{
namespace live
{

namespace
{

constexpr int kMaxVolumeStep = 100; // ampLogValues[0..100], rising

tc::InstrKind kindOf(const strInstrument& i)
{
    if (i.sample.type == mtSampleTypeWavetable)
    {
        return tc::InstrKind::Wavetable;
    }
    switch (i.playMode)
    {
    case playModeLoopForward:
    case playModeLoopBackward:
    case playModePingpong: return tc::InstrKind::Loop;
    case playModeSlice:
    case playModeBeatSlice: return tc::InstrKind::Slice;
    case playModeGranular: return tc::InstrKind::Granular;
    default: return tc::InstrKind::OneShot;
    }
}

// A patch's name without its folder: a project's own patches are stored with one ("/" or "\").
const char* leaf(const char* path)
{
    const char* name = path;
    for (const char* c = path; *c; c++)
    {
        if ((*c == '/' || *c == '\\') && c[1] != '\0')
        {
            name = c + 1;
        }
    }
    return name;
}

} // namespace

void Host::init()
{
    memset(instruments, 0, sizeof(instruments));
    memset(parts, 0, sizeof(parts));
    memset(synths, 0, sizeof(synths));
    counts = {};
    for (SynthPart& p : parts)
    {
        p.voices = -1; // unlike any project's: every one is read
    }
    tracks = 0;
    int unusedTracks = 0;
    int unusedVoices = 0;
    pollProjectChanges(unusedTracks, unusedVoices);
}

tc::InstrumentInfo Host::instrument(int i) const
{
    if (i < 0 || i >= kSampleInstrumentsCount)
    {
        return { false, tc::InstrKind::OneShot, 0, "" };
    }
    const Instrument& s = instruments[i];
    return { s.active != 0, s.kind, s.slices, s.name };
}

// A step's volume replaces the instrument's (mtAudioEngine), so the step is the one nearest to ratio times
// the instrument's own amplitude.
uint8_t Host::volumeStep(int i, float ratio) const
{
    if (i < 0 || i >= kSampleInstrumentsCount || !(ratio > 0.0f)) // NaN too
    {
        return 0;
    }
    const int own = mtProject.instrument[i].volume;
    const float want = ratio * ampLogValues[own < kMaxVolumeStep ? own : kMaxVolumeStep];
    int low = 0;
    int high = kMaxVolumeStep;
    while (low < high) // the first step that is at least as loud
    {
        const int middle = (low + high) / 2;
        if (ampLogValues[middle] < want)
        {
            low = middle + 1;
        }
        else
        {
            high = middle;
        }
    }
    if (low > 0 && want - ampLogValues[low - 1] < ampLogValues[low] - want)
    {
        low--;
    }
    return static_cast<uint8_t>(low);
}

const char* Host::synthName(int slot) const
{
    if (slot < 0 || slot >= kSynthInstrumentsCount || !synths[slot].loaded)
    {
        return nullptr;
    }
    return synths[slot].name;
}

const tl::SynthState& Host::synth(int slot) const
{
    return synths[slot >= 0 && slot < kSynthInstrumentsCount ? slot : 0];
}

// As the Song screen's tempo knob (fSongEdit.cpp): the user's own change, saved with the project.
float Host::setTempo(float bpm)
{
    if (!(bpm > Sequencer::MIN_TEMPO)) // NaN too
    {
        bpm = Sequencer::MIN_TEMPO;
    }
    else if (bpm > Sequencer::MAX_TEMPO)
    {
        bpm = Sequencer::MAX_TEMPO;
    }
    mtProject.values.globalTempo = bpm;
    newFileManager.setProjectStructChanged();
    return sequencer.getCurrentTempo();
}

bool Host::externalClock() const
{
    return !sequencer.isSetInternalClock();
}

bool Host::liveOn() const
{
    return state() == State::on;
}

bool Host::readInstruments()
{
    bool changed = false;
    for (int i = 0; i < kSampleInstrumentsCount; i++)
    {
        const strInstrument& from = mtProject.instrument[i];
        Instrument& to = instruments[i];
        const uint8_t active = from.isActive ? 1 : 0;
        const tc::InstrKind kind = kindOf(from);
        if (to.active == active && to.kind == kind && to.slices == from.sliceNumber &&
            strncmp(to.name, from.sample.file_name, sizeof(from.sample.file_name)) == 0)
        {
            continue;
        }
        to.active = active;
        to.kind = kind;
        to.slices = from.sliceNumber;
        strncpy(to.name, from.sample.file_name, sizeof(from.sample.file_name));
        to.name[sizeof(to.name) - 1] = '\0';
        changed = true;
    }
    return changed;
}

bool Host::readSynths()
{
    bool changed = false;
    for (int i = 0; i < kSynthInstrumentsCount; i++)
    {
        const SynthPartSettings& from = mtProject.values.synthPart[i];
        SynthPart& p = parts[i];
        const int voices = from.voiceCount;
        const int type = from.synthType;
        if (p.voices == voices && p.type == type && strncmp(p.patch, from.patchName, sizeof(from.patchName)) == 0)
        {
            continue;
        }
        p.voices = voices;
        p.type = type;
        strncpy(p.patch, from.patchName, sizeof(from.patchName));
        p.patch[sizeof(p.patch) - 1] = '\0';

        tl::SynthState& s = synths[i];
        s.loaded = voices > 0;
        s.voices = voices > 0 ? voices : 0;
        // the engine's name is a short std::string (no heap), read only on a change
        snprintf(s.engine, sizeof(s.engine), "%s", newFileManager.getSynth()->getInstrumentTypeName(type).c_str());
        snprintf(s.patch, sizeof(s.patch), "%s", leaf(p.patch));
        tc::patchToken(s.patch, s.name, sizeof(s.name));
        changed = true;
    }
    return changed;
}

bool Host::pollProjectChanges(int& tracksOut, int& voiceTotalOut)
{
    const int now = getProjectMaxTracks();
    bool changed = now != tracks;
    tracks = now;
    changed |= readInstruments();
    changed |= readSynths();
    tracksOut = now;
    voiceTotalOut = voiceTotal();
    return changed;
}

void Host::start(const tl::NoteStart&)
{
    counts.starts++;
}

void Host::stop(bool, int, uint32_t)
{
    counts.stops++;
}

void Host::dropped(int, char)
{
    counts.drops++;
}

void Host::allNotesOff()
{
    counts.allOffs++;
}

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
