// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)

#include "livePlayer.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include "live.h"
#include "mtAudioEngine.h"
#include "mtSequencer.h"

using namespace mtAudioEngineConstans;
using mods::live::SampleControls;
using mods::live::SampleTrack;

// playerEngine's `// MT:` functions for Live mode, here so that they reach its state.

void playerEngine::modsLiveClear()
{
    // the song's last effects; with none left, whatever is held below is Live's
    seqFx(0, 0, LEAST_SIGNIFICANT_FX);
    seqFx(0, 0, MOST_SIGNIFICANT_FX);

    const auto& held = trackControlParameter[controlType::sequencerMode];
    if (held[parameterList::filterCutoff])
    {
        endFxFilter(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::fineTune])
    {
        endFxFinetune(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::panning])
    {
        endFxPanning(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::bitDepth])
    {
        endFxBitDepth(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::overdrive])
    {
        endFxOverdrive(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::delaySend])
    {
        endFxDelaySend(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::reverbSend])
    {
        endFxReverbSend(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::samplePlaybeckDirection])
    {
        endFxReversePlayback(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::slice])
    {
        endFxSlice(MOST_SIGNIFICANT_FX);
    }
    if (held[parameterList::startPoint])
    {
        endFxPositionStartPoint(MOST_SIGNIFICANT_FX);
    }
}

// Live's controls off the player, and the filter's resonance as it was: the player is no longer Live's.
void playerEngine::modsLiveEnd(SampleTrack& track)
{
    const auto had = [&track](SampleControls::Control c) { return (track.controls >> c & 1) != 0; };
    if (had(SampleControls::kFilter))
    {
        endFxFilter(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kFineTune))
    {
        endFxFinetune(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kPan))
    {
        endFxPanning(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kBitDepth))
    {
        endFxBitDepth(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kOverdrive))
    {
        endFxOverdrive(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kDelaySend))
    {
        endFxDelaySend(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kReverbSend))
    {
        endFxReverbSend(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kReverse))
    {
        endFxReversePlayback(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kSlice))
    {
        endFxSlice(MOST_SIGNIFICANT_FX);
    }
    if (had(SampleControls::kBegin) || had(SampleControls::kEnd))
    {
        endFxPositionStartPoint(MOST_SIGNIFICANT_FX);
    }
    for (AudioFilterStateVariable* filter : filterPtr)
    {
        filter->modsSetDamp(track.resonance);
    }
    track.controls = 0;
    track.used = false;
}

void playerEngine::modsLiveRestore(SampleTrack& track)
{
    AudioNoInterrupts();
    if (track.used)
    {
        noteOffCut(); // its release too: nothing of Live is left to be heard
        modsLiveEnd(track);
    }
    AudioInterrupts();
}

void playerEngine::modsLiveTaken()
{
    if (mods::live::state() != mods::live::State::on || mods::live::startingNote() != nullptr)
    {
        return; // Live's own note
    }
    const int index = static_cast<int>(this - instrumentPlayer);
    if (index < 0 || index >= kSampleTracks)
    {
        return;
    }
    AudioNoInterrupts();
    SampleTrack* track = mods::live::sampleTrack(index);
    if (track != nullptr && track->used)
    {
        modsLiveEnd(*track);
    }
    AudioInterrupts();
}

bool playerEngine::modsLiveSounds()
{
    // Forced: the note before fades out for a millisecond, and then this one plays
    return playMemPtr[0]->isPlaying() || playMemPtr[0]->envelopeGetState() == AudioPlayMemory::envelopePhaseForced;
}

// A Live note's own attack and release, once CE has set the note's envelope. An instrument without one has
// passEnvelope's (full level at once, off at once), and one that loops or follows a wavetable keeps its own.
void playerEngine::modsLiveAmpEnvelope()
{
    if (mods::live::state() != mods::live::State::on)
    {
        return;
    }
    const SampleControls* c = mods::live::startingNote();
    const envelopeGenerator::strEnv& own = mtProject.instrument[currentInstrument_idx].envelope[envAmp];
    if (c == nullptr || (own.enable && own.loop) ||
        (!c->has(SampleControls::kAttack) && !c->has(SampleControls::kRelease)))
    {
        return;
    }
    for (AudioPlayMemory* player : playMemPtr)
    {
        player->envelopeSetPassFlag(0);
        if (c->has(SampleControls::kAttack))
        {
            player->envelopeAttack(c->value[SampleControls::kAttack]);
        }
        if (c->has(SampleControls::kRelease))
        {
            player->envelopeRelease(c->value[SampleControls::kRelease]);
        }
    }
}

bool playerEngine::modsLiveNoteOn(uint8_t instrument, int8_t note, int8_t volume, const SampleControls& c,
                                  SampleTrack& track)
{
    if (mtProject.instrument[instrument].isActive != 1 || isBlockedNoteOn[instrument])
    {
        return false;
    }
    const strInstrument& own = mtProject.instrument[instrument];
    const uint16_t start = c.has(SampleControls::kBegin) ? c.value[SampleControls::kBegin] : own.startPoint;
    const uint16_t end = c.has(SampleControls::kEnd) ? c.value[SampleControls::kEnd] : own.endPoint;
    const bool points = c.has(SampleControls::kBegin) || c.has(SampleControls::kEnd); // CE's players skip Begin >= End

    int8_t fineTune = 0;
    if (c.has(SampleControls::kFineTune))
    {
        const mods::live::Pitch p = mods::live::addFineTune(
          note, own.fineTune, static_cast<int16_t>(c.value[SampleControls::kFineTune]), own.playMode != playModeBeatSlice);
        note = static_cast<int8_t>(p.note);
        fineTune = static_cast<int8_t>(p.cents);
    }

    AudioNoInterrupts();
    currentInstrument_idx = instrument;
    currentNote = note;
    modsLiveClear(); // for this instrument, as the sequencer's note-on ends the effects before it

    auto& held = trackControlParameter[controlType::sequencerMode];
    auto& value = currentSeqModValues;
    if (c.has(SampleControls::kFilter))
    {
        held[parameterList::filterCutoff] = held[parameterList::filterType] = held[parameterList::filterEnable] = 1;
        value.filterCutoff = c.value[SampleControls::kFilter] / 65535.0f;
        value.filterType = c.filterType;
        value.filterEnable = 1;
    }
    if (c.has(SampleControls::kPan))
    {
        held[parameterList::panning] = 1;
        value.panning = c.value[SampleControls::kPan];
    }
    if (c.has(SampleControls::kBitDepth))
    {
        held[parameterList::bitDepth] = 1;
        value.bitDepth = c.value[SampleControls::kBitDepth];
    }
    if (c.has(SampleControls::kOverdrive))
    {
        held[parameterList::overdrive] = 1;
        value.overdrive = c.value[SampleControls::kOverdrive];
    }
    if (c.has(SampleControls::kDelaySend))
    {
        held[parameterList::delaySend] = 1;
        value.delaySend = c.value[SampleControls::kDelaySend];
    }
    if (c.has(SampleControls::kReverbSend))
    {
        held[parameterList::reverbSend] = 1;
        value.reverbSend = c.value[SampleControls::kReverbSend];
    }
    if (c.has(SampleControls::kFineTune))
    {
        held[parameterList::fineTune] = 1;
        value.fineTune = fineTune;
        setFxFinetune();
    }
    if (c.has(SampleControls::kReverse))
    {
        held[parameterList::samplePlaybeckDirection] = 1;
        value.reversePlayback = 1;
        setFxReverse();
    }
    if (c.has(SampleControls::kSlice))
    {
        held[parameterList::slice] = 1;
        value.slice = c.value[SampleControls::kSlice];
        setFxSlice();
    }
    if (points)
    {
        held[parameterList::startPoint] = 1;
        modSeqPoints(start, end, MOST_SIGNIFICANT_FX);
    }

    if (!track.used)
    {
        track.resonance = filterPtr[0]->modsDamp();
        track.used = true;
    }
    track.controls = c.set;
    const bool started = noteOn(instrument, note, volume, 0, 0, 0, 0) != 0;

    if (c.has(SampleControls::kFilter) || c.has(SampleControls::kResonance))
    {
        const float resonance = c.has(SampleControls::kResonance)
                                  ? c.value[SampleControls::kResonance] / 65535.0f * RESONANCE_MAX
                                  : own.resonance;
        for (AudioFilterStateVariable* filter : filterPtr)
        {
            filter->resonance(resonance + RESONANCE_OFFSET);
        }
        if (!own.filterEnable && c.has(SampleControls::kFilter))
        {
            modCutoff(value.filterCutoff); // noteOn leaves it to an envelope that doesn't run with the filter off
        }
    }
    AudioInterrupts();
    return started;
}

#endif // MT_HAS_LIVE && !MT_HOST_TEST
