#include "mtStructs.h"
#if MT_SYNTH_PARTS > 3 // MT: main loop only; Synth::init fills it
#include "modsSdram.h"
MT_SDRAM(SynthPartSettings) SynthPartsSettings::extra[kSynthInstrumentsCount - kSynthPartsInFile];
#endif

void strMtValues::setDefaultTrackName(int trackIdx)
{
    assert(trackIdx < kMaxAllTracksInTrackers);

    if (trackIdx < kSampleTracks)
    {
        sprintf(TrackNames[trackIdx], "Track %d", trackIdx + 1);
    }
    else
    {
        sprintf(midiTrackNames[trackIdx - kSampleTracks], "Midi %d", trackIdx + 1);
    }
}
