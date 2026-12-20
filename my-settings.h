// MY SETTINGS: change a value, save, then run build.sh in the folder above mtplus.
//
// Change only the numbers and the names in quotes. A value that can't work stops the build with a
// message that says why.

#pragma once

// ---- Voices --------------------------------------------------------------------------------------

// Voices that all the synths share. 1 to 96. (Polyend's firmware: 8.)
// More doesn't slow anything down until they play. Past what the Tracker can keep up with, the synths
// cut out for a moment.
#define MY_TOTAL_VOICES 32

// The most that one synth can have. 1 to 8: the synth engines can't go past 8.
#define MY_VOICES_PER_SYNTH 8

// ---- What a new project starts with ---------------------------------------------------------------

// Synth, then voices. 0 voices = Off.
// The name is the one the Tracker shows, in capitals. One that isn't on your card gets another synth.
#define MY_SYNTH_1  "ACD",  1
#define MY_SYNTH_2  "FAT",  1
#define MY_SYNTH_3  "WTFM", 1
#define MY_SYNTH_4  "PERC", 1
#define MY_SYNTH_5  "ACD",  0
#define MY_SYNTH_6  "ACD",  0
#define MY_SYNTH_7  "ACD",  0
#define MY_SYNTH_8  "ACD",  0
#define MY_SYNTH_9  "ACD",  0
#define MY_SYNTH_10 "ACD",  0
#define MY_SYNTH_11 "ACD",  0
#define MY_SYNTH_12 "ACD",  0
