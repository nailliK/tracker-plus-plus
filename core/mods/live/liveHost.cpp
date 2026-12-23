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

// Bits: the pitches the song (or a pad) holds on each synth part, kept with Live off too, so that a pitch it holds
// when Live goes on is known.
uint32_t songHeld[kSynthInstrumentsCount][4];

// Tidal's names of the controls that a note may ask for in vain: a looping envelope's.
struct Name
{
    tc::TMod control;
    const char* name;
};
constexpr Name kNames[] = {
    { tc::TMod::Attack, "attack" },
    { tc::TMod::Release, "release" },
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
    memset(controlled, 0, sizeof(controlled));
    memset(songValues, 0, sizeof(songValues));
    sending = false;
    synthNotesOn = 0;
    starting = nullptr;
    memset(ignored, 0, sizeof(ignored));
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

SampleTrack* sampleTrack(int track)
{
    return state() == State::on ? memory::parts()->host.sampleTrack(track) : nullptr;
}

bool synthNote(int part, uint8_t note, bool on)
{
    Parts* parts = memory::parts();
    if (part < 0 || part >= kSynthInstrumentsCount || note > 127 || (parts != nullptr && parts->host.isSending()))
    {
        return true;
    }
    disableAudioInterrupt();
    uint32_t& word = songHeld[part][note >> 5];
    const uint32_t bit = 1u << (note & 31);
    word = on ? word | bit : word & ~bit;
    const bool send = state() != State::on || parts->host.otherSynthNote(part, note, on);
    enableAudioInterrupt();
    return send;
}

void synthAllOff(int part)
{
    Parts* parts = memory::parts();
    if (part < 0 || part >= kSynthInstrumentsCount || (parts != nullptr && parts->host.isSending()))
    {
        return;
    }
    disableAudioInterrupt();
    memset(songHeld[part], 0, sizeof(songHeld[part]));
    enableAudioInterrupt();
}

void synthParam(int param, int part, int source, const float* value)
{
    if (state() != State::on || part < 0 || part >= kSynthInstrumentsCount)
    {
        return;
    }
    memory::parts()->host.otherSynthParam(param, part, source, value); // CE's own masks the interrupt around it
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

namespace
{

// A synth note's controls on its part, as a step's synth effects set them (audioEngine::seqSynthFx), in the first
// effect's place, as a Live sample note takes the first effect's place on its track (playerEngine::modsLiveClear).
// The part's own settings (gain too) stay as they are, and nothing is saved.
constexpr audioEngine::SynthValuesSource kLiveSource = audioEngine::SynthValuesSource::kFx1;
static_assert(mtAudioEngineConstans::MOST_SIGNIFICANT_FX == 0, "the first effect's place is kFx1 (audioEngine::fxNumberToSynthValuesSource)");
constexpr audioEngine::SynthParam kLiveParams[] = {
    audioEngine::SynthParam::kPanning, audioEngine::SynthParam::kReverbSend, audioEngine::SynthParam::kDelaySend,
    audioEngine::SynthParam::kMacro1,  audioEngine::SynthParam::kMacro2,     audioEngine::SynthParam::kMacro3,
    audioEngine::SynthParam::kMacro4,  audioEngine::SynthParam::kMacro5,     audioEngine::SynthParam::kMacro6,
};
static_assert(sizeof(kLiveParams) / sizeof(kLiveParams[0]) == Host::kSynthControls, "Host keeps the song's value of each");
static_assert(static_cast<int>(tc::TMod::Macro6) - static_cast<int>(tc::TMod::Macro1) == 5 &&
                audioEngine::SynthParam::kMacro6 - audioEngine::SynthParam::kMacro1 == 5,
              "six macros in order on both sides");

// The Tracker's value for a control (tc::TMod's units: Pan, Reverb and Delay 0..100, a macro 0..65535 of its range).
bool synthParam(tc::TMod control, uint16_t v, audioEngine::SynthParam& param, float& value)
{
    switch (control)
    {
    case tc::TMod::Pan: // 50: the centre, CE's 0 of -100..100
        param = audioEngine::SynthParam::kPanning;
        value = static_cast<float>(2 * (static_cast<int>(v) - 50));
        return true;
    case tc::TMod::Reverb:
        param = audioEngine::SynthParam::kReverbSend;
        value = static_cast<float>(v);
        return true;
    case tc::TMod::Delay:
        param = audioEngine::SynthParam::kDelaySend;
        value = static_cast<float>(v);
        return true;
    default:
        if (control >= tc::TMod::Macro1 && control <= tc::TMod::Macro6)
        {
            param = static_cast<audioEngine::SynthParam>(audioEngine::SynthParam::kMacro1 +
                                                         (static_cast<int>(control) - static_cast<int>(tc::TMod::Macro1)));
            value = static_cast<float>(v) * (static_cast<float>(kCCMaxValue - kCCMinValue) / 65535.0f) + kCCMinValue;
            return true;
        }
        return false;
    }
}

} // namespace

// As Sequencer::sendNoteOn sends a step's note: first the note's controls on the part, the last note's in place of
// any before.
void Host::startSynth(const tl::NoteStart& n)
{
    if (n.target < 0 || n.target >= kSynthInstrumentsCount)
    {
        return;
    }
    const tc::Entry& e = *n.e;
    if (e.vel == 0 || sequencer.synthsMutedForMods() || sequencer.trackMutedForMods(n.slot))
    {
        return;
    }
    for (SynthNote& place : synthNotes[n.target]) // the engine's VoicePool keeps a part to kVoices notes: one is free
    {
        if (place.id == 0)
        {
            setSynthControls(n.target, n.slot, e);
            place = { n.id, e.note, static_cast<uint8_t>(n.slot), true };
            synthNotesOn++;
            sending = true;
            sendMidiNoteOn(e.note, e.vel, n.target + 1, true);
            sending = false;
            return;
        }
    }
}

void Host::setSynthControls(int part, int slot, const tc::Entry& e)
{
    sending = true;
    for (int i = 0; i < kSynthControls; i++)
    {
        if (!controlled[part]) // the song's, given back at its next note on the part
        {
            const std::optional<float> v = engine.modsSynthParam(kLiveParams[i], part, kLiveSource);
            songValues[part][i] = { v.value_or(0.0f), v.has_value() };
        }
        engine.cleanSynthParam(kLiveParams[i], part, kLiveSource);
    }
    for (int i = 0; i < e.nmods; i++)
    {
        audioEngine::SynthParam param;
        float value;
        if (synthParam(static_cast<tc::TMod>(e.modId[i]), e.modVal[i], param, value))
        {
            engine.setSynthParam(param, part, value, kLiveSource);
        }
        else
        {
            ignored[slot] |= 1u << e.modId[i];
        }
    }
    controlled[part] = true;
    sending = false;
}

void Host::giveBackControls(int part)
{
    sending = true;
    for (int i = 0; i < kSynthControls; i++)
    {
        const SongValue& v = songValues[part][i];
        if (v.set)
        {
            engine.setSynthParam(kLiveParams[i], part, v.value, kLiveSource);
        }
        else
        {
            engine.cleanSynthParam(kLiveParams[i], part, kLiveSource);
        }
    }
    controlled[part] = false;
    sending = false;
}

bool Host::liveHolds(int part, uint8_t note) const
{
    for (const SynthNote& n : synthNotes[part])
    {
        if (n.on && n.note == note)
        {
            return true;
        }
    }
    return false;
}

bool Host::otherSynthNote(int part, uint8_t note, bool on)
{
    if (on)
    {
        if (controlled[part]) // the song's note: the part's controls are the song's again
        {
            giveBackControls(part);
        }
        return true;
    }
    return !liveHolds(part, note);
}

void Host::otherSynthParam(int param, int part, int source, const float* value)
{
    if (sending || !controlled[part] || source != static_cast<int>(kLiveSource))
    {
        return;
    }
    for (int i = 0; i < kSynthControls; i++)
    {
        if (static_cast<int>(kLiveParams[i]) == param) // the song's step: on the part now, and kept for later
        {
            songValues[part][i] = { value != nullptr ? *value : 0.0f, value != nullptr };
        }
    }
}

void Host::releaseControls(const tl::Runtime& rt)
{
    for (int part = 0; part < kSynthInstrumentsCount; part++)
    {
        if (!controlled[part])
        {
            continue;
        }
        bool live = false;
        for (int slot = 0; slot < tc::kSlots && !live; slot++)
        {
            live = sources[slot] == kFirstSynth + part && rt.status(slot).state != tl::SlotStatus::Stopped;
        }
        disableAudioInterrupt();
        bool sounding = false;
        for (const SynthNote& n : synthNotes[part])
        {
            sounding = sounding || n.on;
        }
        if (!live && !sounding)
        {
            giveBackControls(part);
        }
        enableAudioInterrupt();
    }
}

// A part has one note-off for a pitch: while another note holds it, Live's or the song's, that one's end is the end
// of both. Live's last note on a part that the song still plays gives the part the song's controls back.
void Host::endSynthNote(int part, SynthNote& n)
{
    if (!n.on)
    {
        return;
    }
    n.on = false;
    synthNotesOn--;
    const uint32_t* song = songHeld[part];
    if (controlled[part] && (song[0] | song[1] | song[2] | song[3]) != 0)
    {
        bool live = false;
        for (const SynthNote& other : synthNotes[part])
        {
            live = live || other.on;
        }
        if (!live)
        {
            giveBackControls(part);
        }
    }
    if (liveHolds(part, n.note) || (song[n.note >> 5] >> (n.note & 31) & 1) != 0)
    {
        return;
    }
    sending = true;
    sendMidiNoteOff(n.note, 0, part + 1, true);
    sending = false;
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
        // a note that took the player since (the song's, a pad's) has its own end
        if (!sampleRefused[target] && sampleTracks[target].used && !padHolds(target))
        {
            instrumentPlayer[target].noteOff();
        }
    }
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
        if (controlled[part]) // the song's values again
        {
            giveBackControls(part);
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
        if (sampleId[t] != 0 && (sampleRefused[t] || padHolds(t) || !sampleTracks[t].used ||
                                !instrumentPlayer[t].modsLiveSounds()))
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

// A pattern's controls that the Tracker doesn't play, all in one line, once for each pass that has them (protocol
// section 5).
void Host::warnIgnored(tl::Server& server)
{
    for (int slot = 0; slot < tc::kSlots; slot++)
    {
        if (ignored[slot] == 0)
        {
            continue;
        }
        disableAudioInterrupt();
        const uint32_t which = ignored[slot];
        ignored[slot] = 0;
        enableAudioInterrupt();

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
