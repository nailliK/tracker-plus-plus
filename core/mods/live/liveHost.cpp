// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)

#include "liveHost.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstdio>
#include <cstring>
#include <string>

#include "Synth.h"
#include "ampLogarythmicValues.h"
#include "fileManager.h"
#include "interruptsControl.h"
#include "live.h"
#include "liveMemory.h"
#include "mapping.h"
#include "mtAudioEngine.h"
#include "mtMidi.h"
#include "mtSequencer.h"

namespace mods
{
namespace live
{

namespace
{

constexpr int kMaxVolumeStep = 100; // ampLogValues[0..100], rising
constexpr uint32_t kWarnEveryMs = 1000;

// Tidal's names of the controls that a note may ask for in vain: all of a synth's, a looping envelope's.
struct Name
{
    tc::TMod control;
    const char* name;
};
constexpr Name kNames[] = {
    { tc::TMod::Pan, "pan" },         { tc::TMod::Reverb, "room" },     { tc::TMod::Delay, "delay" },
    { tc::TMod::Attack, "attack" },   { tc::TMod::Release, "release" }, { tc::TMod::Macro1, "macro1" },
    { tc::TMod::Macro2, "macro2" },   { tc::TMod::Macro3, "macro3" },   { tc::TMod::Macro4, "macro4" },
    { tc::TMod::Macro5, "macro5" },   { tc::TMod::Macro6, "macro6" },
};
static_assert(static_cast<int>(tc::TMod::Count) <= 32, "Host::ignored holds a bit for each");
constexpr const char* kNothingOne = " does nothing on this sound";
constexpr const char* kNothingMore = " do nothing on this sound";
constexpr size_t kWarningBytes = 120;
constexpr size_t longestWarning() // every name, each with ", ", and the longer ending
{
    size_t bytes = std::char_traits<char>::length(kNothingMore) + 1;
    for (const Name& n : kNames)
    {
        bytes += std::char_traits<char>::length(n.name) + 2;
    }
    return bytes;
}
static_assert(longestWarning() <= kWarningBytes, "Host::warnIgnored's line holds every name");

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

// A pad or a MIDI note held on the track (CE's recOpen) has its player: the song's steps leave it alone too
// (Sequencer::play_microStep), and so do Live's notes, and its note-off is the pad's.
bool padHolds(int track)
{
    return sequencer.ptrPlayer->track[track].recOpen != 0;
}

} // namespace

void Host::init()
{
    memset(instruments, 0, sizeof(instruments));
    memset(parts, 0, sizeof(parts));
    memset(synths, 0, sizeof(synths));
    memset(sampleId, 0, sizeof(sampleId));
    memset(sampleTracks, 0, sizeof(sampleTracks));
    memset(synthNotes, 0, sizeof(synthNotes));
    synthNotesOn = 0;
    starting = nullptr;
    memset(ignored, 0, sizeof(ignored));
    memset(ignoredTold, 0, sizeof(ignoredTold));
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

// As the Song screen's tempo knob (fSongEdit.cpp): the user's own change, saved with the project. A Tempo effect
// that the song left would hide it, so it ends. An export has the song's own tempo: nothing changes until it is over.
float Host::setTempo(float bpm)
{
    if (sequencer.isRenderMode())
    {
        return sequencer.getCurrentTempo();
    }
    if (!(bpm > Sequencer::MIN_TEMPO)) // NaN too
    {
        bpm = Sequencer::MIN_TEMPO;
    }
    else if (bpm > Sequencer::MAX_TEMPO)
    {
        bpm = Sequencer::MAX_TEMPO;
    }
    disableAudioInterrupt();
    mtProject.values.globalTempo = bpm;
    sequencer.endTempoFxForMods();
    enableAudioInterrupt();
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

const SampleControls* startingNote()
{
    return memory::parts()->host.startingControls();
}

void Host::start(const tl::NoteStart& n)
{
    sources[n.slot] = static_cast<uint8_t>(n.synth ? kFirstSynth + n.target : kFirstSample + n.e->chan);
    if (n.synth)
    {
        startSynth(n);
    }
    else
    {
        startSample(n);
    }
}

void Host::forgetSources()
{
    for (volatile uint8_t& s : sources)
    {
        s = kNoSource;
    }
}

void Host::startSample(const tl::NoteStart& n)
{
    if (n.target < 0 || n.target >= kSampleTracks)
    {
        return;
    }
    const tc::Entry& e = *n.e;
    sampleId[n.target] = n.id;
    sampleRefused[n.target] = true;
    if (e.chan >= kSampleInstrumentsCount || sequencer.trackMutedForMods(n.slot) || padHolds(n.target))
    {
        return;
    }

    SampleControls c = {};
    uint32_t nothing = 0;
    for (int i = 0; i < e.nmods; i++)
    {
        const uint16_t v = e.modVal[i];
        switch (static_cast<tc::TMod>(e.modId[i]))
        {
        case tc::TMod::Slice: c.put(SampleControls::kSlice, v); break;
        case tc::TMod::FineTune: c.put(SampleControls::kFineTune, v); break;
        case tc::TMod::CutoffLP:
            c.filterType = lowPass;
            c.put(SampleControls::kFilter, v);
            break;
        case tc::TMod::CutoffHP:
            c.filterType = highPass;
            c.put(SampleControls::kFilter, v);
            break;
        case tc::TMod::CutoffBP:
            c.filterType = bandPass;
            c.put(SampleControls::kFilter, v);
            break;
        case tc::TMod::Pan: c.put(SampleControls::kPan, v); break;
        case tc::TMod::Begin: c.put(SampleControls::kBegin, v); break;
        case tc::TMod::End: c.put(SampleControls::kEnd, v); break;
        case tc::TMod::Reverse: c.put(SampleControls::kReverse, v); break;
        case tc::TMod::Resonance: c.put(SampleControls::kResonance, v); break;
        case tc::TMod::Release: c.put(SampleControls::kRelease, v); break;
        case tc::TMod::Attack: c.put(SampleControls::kAttack, v); break;
        case tc::TMod::Overdrive: c.put(SampleControls::kOverdrive, v); break;
        case tc::TMod::BitDepth: c.put(SampleControls::kBitDepth, v); break;
        case tc::TMod::Reverb: c.put(SampleControls::kReverbSend, v); break;
        case tc::TMod::Delay: c.put(SampleControls::kDelaySend, v); break;
        default: nothing |= 1u << e.modId[i]; break;
        }
    }
    const auto& envelope = mtProject.instrument[e.chan].envelope[envAmp];
    if (envelope.enable && envelope.loop) // playerEngine::modsLiveAmpEnvelope
    {
        for (const tc::TMod m : { tc::TMod::Attack, tc::TMod::Release })
        {
            if (c.has(m == tc::TMod::Attack ? SampleControls::kAttack : SampleControls::kRelease))
            {
                nothing |= 1u << static_cast<int>(m);
            }
        }
    }
    ignored[n.slot] |= nothing;

    starting = &c;
    const int8_t volume = e.vel <= kMaxVolumeStep ? static_cast<int8_t>(e.vel) : -1; // 255: the instrument's
    sampleRefused[n.target] =
      !instrumentPlayer[n.target].modsLiveNoteOn(e.chan, static_cast<int8_t>(e.note), volume, c, sampleTracks[n.target]);
    starting = nullptr;
}

// As Sequencer::sendNoteOn sends a step's note.
void Host::startSynth(const tl::NoteStart& n)
{
    if (n.target < 0 || n.target >= kSynthInstrumentsCount)
    {
        return;
    }
    const tc::Entry& e = *n.e;
    for (int i = 0; i < e.nmods; i++)
    {
        ignored[n.slot] |= 1u << e.modId[i];
    }
    if (e.vel == 0 || sequencer.synthsMutedForMods() || sequencer.trackMutedForMods(n.slot))
    {
        return;
    }
    for (SynthNote& place : synthNotes[n.target]) // the engine's VoicePool keeps a part to kVoices notes: one is free
    {
        if (place.id == 0)
        {
            place = { n.id, e.note, static_cast<uint8_t>(n.slot), true };
            synthNotesOn++;
            sendMidiNoteOn(e.note, e.vel, n.target + 1, true);
            return;
        }
    }
}

// A part has one note-off for a pitch: while another live note holds it, that one's end is the end of both.
void Host::endSynthNote(int part, SynthNote& n)
{
    if (!n.on)
    {
        return;
    }
    n.on = false;
    synthNotesOn--;
    for (const SynthNote& other : synthNotes[part])
    {
        if (other.on && other.note == n.note)
        {
            return;
        }
    }
    sendMidiNoteOff(n.note, 0, part + 1, true);
}

void Host::stop(bool synth, int target, uint32_t id)
{
    if (synth)
    {
        if (target < 0 || target >= kSynthInstrumentsCount)
        {
            return;
        }
        for (SynthNote& n : synthNotes[target])
        {
            if (n.id == id)
            {
                endSynthNote(target, n);
                n.id = 0;
                return;
            }
        }
    }
    else if (target >= 0 && target < kSampleTracks && sampleId[target] == id)
    {
        sampleId[target] = 0;
        if (!sampleRefused[target] && !padHolds(target)) // a pad that took the player since has its own note-off
        {
            instrumentPlayer[target].noteOff();
        }
    }
}

void Host::dropped(int, char)
{
}

// A sample's player fades with CE's own mute; a synth part doesn't know the track its note is from.
void Host::muteBlock()
{
    if (synthNotesOn == 0)
    {
        return;
    }
    const bool all = sequencer.synthsMutedForMods();
    for (int part = 0; part < kSynthInstrumentsCount; part++)
    {
        for (SynthNote& n : synthNotes[part])
        {
            if (n.on && (all || sequencer.trackMutedForMods(n.slot)))
            {
                endSynthNote(part, n);
            }
        }
    }
}

void Host::allNotesOff(bool silence)
{
    disableAudioInterrupt();
    for (int t = 0; t < kSampleTracks; t++)
    {
        instrumentPlayer[t].modsLiveRestore(sampleTracks[t]);
        sampleId[t] = 0;
    }
    for (int part = 0; part < kSynthInstrumentsCount; part++)
    {
        for (SynthNote& n : synthNotes[part])
        {
            endSynthNote(part, n);
            n.id = 0;
        }
    }
    enableAudioInterrupt();
    if (silence)
    {
        for (int part = 0; part < kSynthInstrumentsCount; part++)
        {
            if (synths[part].loaded)
            {
                newFileManager.getSynth()->silencePart(part);
            }
        }
    }
}

void Host::pollFinished(tl::Runtime& rt)
{
    for (int t = 0; t < kSampleTracks; t++)
    {
        uint32_t id = 0;
        disableAudioInterrupt(); // a start in between would give this note's end to the next one
        if (sampleId[t] != 0 && (sampleRefused[t] || padHolds(t) || !instrumentPlayer[t].modsLiveSounds()))
        {
            id = sampleId[t];
            sampleId[t] = 0;
        }
        enableAudioInterrupt();
        if (id != 0)
        {
            rt.finished(id);
        }
    }
}

// A pattern's controls that the Tracker doesn't play, all in one line, at most once a second.
void Host::warnIgnored(tl::Server& server, uint32_t nowMs)
{
    for (int slot = 0; slot < tc::kSlots; slot++)
    {
        if (ignored[slot] == 0 || (ignoredTold[slot] && nowMs - ignoredToldMs[slot] < kWarnEveryMs))
        {
            continue;
        }
        disableAudioInterrupt();
        const uint32_t which = ignored[slot];
        ignored[slot] = 0;
        enableAudioInterrupt();
        ignoredTold[slot] = true;
        ignoredToldMs[slot] = nowMs;

        char msg[kWarningBytes];
        int used = 0;
        int count = 0;
        for (const Name& n : kNames)
        {
            if ((which >> static_cast<int>(n.control) & 1) != 0)
            {
                used += snprintf(msg + used, sizeof(msg) - used, used ? ", %s" : "%s", n.name);
                count++;
            }
        }
        snprintf(msg + used, sizeof(msg) - used, "%s",
                 count == 0 ? "a control does nothing on this sound" : count == 1 ? kNothingOne : kNothingMore);
        server.warn("ignored", slot, msg);
    }
}

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
