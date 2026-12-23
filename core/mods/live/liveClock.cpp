// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)

#include "liveClock.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include "interruptsControl.h"
#include "live.h"
#include "liveMemory.h"
#include "mtSequencer.h"

namespace mods
{
namespace live
{

namespace
{

// DTCM: the clock (32 bytes) and a flag.
Clock gClock;
volatile bool gOverload;

void play(bool stopped)
{
    Parts* parts = memory::parts(); // made before Live can go on
    const Sequence now = { !stopped && sequencer.isPlay(),
                           !sequencer.isSetInternalClock() && !sequencer.isPlayingSelection(),
                           sequencer.getSeqTimer(), static_cast<uint8_t>(sequencer.ptrPlayer->globalPos) };
    const int64_t ticks = gClock.block(now);
    parts->host.muteBlock();
    // With an external clock the tempo reads 0 until its second pulse, and after a second without one: the engine
    // keeps the last one it had.
    parts->runtime.tick(tc::Transport{ now.playing, ticks, sequencer.getCurrentTempo(), gClock.pulse() });
}

} // namespace

void audioBlock()
{
    if (state() == State::on)
    {
        play(sequencer.isRenderMode());
    }
}

void synthOverloaded()
{
    if (state() == State::on)
    {
        gOverload = true;
    }
}

void resetClock()
{
    gClock.reset();
    gOverload = false;
}

// AudioStream::renderMode keeps the audio interrupt out from here on, and the first block is rendered in the
// next main-loop pass at the earliest (mtAudioExport::update), after this. Once an export, whether the Tracker played
// or not: a Stop (the Project screen's, before every export) ends Live's notes but leaves its controls held on the
// sample tracks, and the song's notes would start with them.
void stopForExport()
{
    Parts* parts = memory::parts();
    if (state() != State::on || parts->exportStopped)
    {
        return;
    }
    parts->exportStopped = true;
    disableAudioInterrupt();
    play(true);
    enableAudioInterrupt();
    parts->host.allNotesOff(true); // the releases too: nothing of Live's rings into the file; the tracks given back
}

void exportOver()
{
    if (Parts* parts = memory::parts())
    {
        parts->exportStopped = false;
    }
}

ClockEvents takeClockEvents()
{
    disableAudioInterrupt();
    const ClockEvents e = { gClock.takeEvents(), gClock.isPlaying(), gOverload };
    gOverload = false;
    enableAudioInterrupt();
    return e;
}

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
