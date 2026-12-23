// SPDX-License-Identifier: GPL-3.0-or-later
// The synths as my-settings.h, at the top of the firmware repo, sets them. The firmware and the
// simulator build with the same file, so both have the same synths and voices. The build puts the
// repo's top folder on the include path.
#pragma once
#include "my-settings.h"

// As many synths as MY_SYNTH_n lines, counted as core/mods/mySynthsCount.h counts MT_SYNTH_PARTS: at most 99.
#if defined(MY_SYNTH_100)
#error "my-settings.h: at most 99 synths: the pattern editor shows S1 to S99"
#elif defined(MY_SYNTH_99)
#define TL_MY_SYNTHS 99
#elif defined(MY_SYNTH_98)
#define TL_MY_SYNTHS 98
#elif defined(MY_SYNTH_97)
#define TL_MY_SYNTHS 97
#elif defined(MY_SYNTH_96)
#define TL_MY_SYNTHS 96
#elif defined(MY_SYNTH_95)
#define TL_MY_SYNTHS 95
#elif defined(MY_SYNTH_94)
#define TL_MY_SYNTHS 94
#elif defined(MY_SYNTH_93)
#define TL_MY_SYNTHS 93
#elif defined(MY_SYNTH_92)
#define TL_MY_SYNTHS 92
#elif defined(MY_SYNTH_91)
#define TL_MY_SYNTHS 91
#elif defined(MY_SYNTH_90)
#define TL_MY_SYNTHS 90
#elif defined(MY_SYNTH_89)
#define TL_MY_SYNTHS 89
#elif defined(MY_SYNTH_88)
#define TL_MY_SYNTHS 88
#elif defined(MY_SYNTH_87)
#define TL_MY_SYNTHS 87
#elif defined(MY_SYNTH_86)
#define TL_MY_SYNTHS 86
#elif defined(MY_SYNTH_85)
#define TL_MY_SYNTHS 85
#elif defined(MY_SYNTH_84)
#define TL_MY_SYNTHS 84
#elif defined(MY_SYNTH_83)
#define TL_MY_SYNTHS 83
#elif defined(MY_SYNTH_82)
#define TL_MY_SYNTHS 82
#elif defined(MY_SYNTH_81)
#define TL_MY_SYNTHS 81
#elif defined(MY_SYNTH_80)
#define TL_MY_SYNTHS 80
#elif defined(MY_SYNTH_79)
#define TL_MY_SYNTHS 79
#elif defined(MY_SYNTH_78)
#define TL_MY_SYNTHS 78
#elif defined(MY_SYNTH_77)
#define TL_MY_SYNTHS 77
#elif defined(MY_SYNTH_76)
#define TL_MY_SYNTHS 76
#elif defined(MY_SYNTH_75)
#define TL_MY_SYNTHS 75
#elif defined(MY_SYNTH_74)
#define TL_MY_SYNTHS 74
#elif defined(MY_SYNTH_73)
#define TL_MY_SYNTHS 73
#elif defined(MY_SYNTH_72)
#define TL_MY_SYNTHS 72
#elif defined(MY_SYNTH_71)
#define TL_MY_SYNTHS 71
#elif defined(MY_SYNTH_70)
#define TL_MY_SYNTHS 70
#elif defined(MY_SYNTH_69)
#define TL_MY_SYNTHS 69
#elif defined(MY_SYNTH_68)
#define TL_MY_SYNTHS 68
#elif defined(MY_SYNTH_67)
#define TL_MY_SYNTHS 67
#elif defined(MY_SYNTH_66)
#define TL_MY_SYNTHS 66
#elif defined(MY_SYNTH_65)
#define TL_MY_SYNTHS 65
#elif defined(MY_SYNTH_64)
#define TL_MY_SYNTHS 64
#elif defined(MY_SYNTH_63)
#define TL_MY_SYNTHS 63
#elif defined(MY_SYNTH_62)
#define TL_MY_SYNTHS 62
#elif defined(MY_SYNTH_61)
#define TL_MY_SYNTHS 61
#elif defined(MY_SYNTH_60)
#define TL_MY_SYNTHS 60
#elif defined(MY_SYNTH_59)
#define TL_MY_SYNTHS 59
#elif defined(MY_SYNTH_58)
#define TL_MY_SYNTHS 58
#elif defined(MY_SYNTH_57)
#define TL_MY_SYNTHS 57
#elif defined(MY_SYNTH_56)
#define TL_MY_SYNTHS 56
#elif defined(MY_SYNTH_55)
#define TL_MY_SYNTHS 55
#elif defined(MY_SYNTH_54)
#define TL_MY_SYNTHS 54
#elif defined(MY_SYNTH_53)
#define TL_MY_SYNTHS 53
#elif defined(MY_SYNTH_52)
#define TL_MY_SYNTHS 52
#elif defined(MY_SYNTH_51)
#define TL_MY_SYNTHS 51
#elif defined(MY_SYNTH_50)
#define TL_MY_SYNTHS 50
#elif defined(MY_SYNTH_49)
#define TL_MY_SYNTHS 49
#elif defined(MY_SYNTH_48)
#define TL_MY_SYNTHS 48
#elif defined(MY_SYNTH_47)
#define TL_MY_SYNTHS 47
#elif defined(MY_SYNTH_46)
#define TL_MY_SYNTHS 46
#elif defined(MY_SYNTH_45)
#define TL_MY_SYNTHS 45
#elif defined(MY_SYNTH_44)
#define TL_MY_SYNTHS 44
#elif defined(MY_SYNTH_43)
#define TL_MY_SYNTHS 43
#elif defined(MY_SYNTH_42)
#define TL_MY_SYNTHS 42
#elif defined(MY_SYNTH_41)
#define TL_MY_SYNTHS 41
#elif defined(MY_SYNTH_40)
#define TL_MY_SYNTHS 40
#elif defined(MY_SYNTH_39)
#define TL_MY_SYNTHS 39
#elif defined(MY_SYNTH_38)
#define TL_MY_SYNTHS 38
#elif defined(MY_SYNTH_37)
#define TL_MY_SYNTHS 37
#elif defined(MY_SYNTH_36)
#define TL_MY_SYNTHS 36
#elif defined(MY_SYNTH_35)
#define TL_MY_SYNTHS 35
#elif defined(MY_SYNTH_34)
#define TL_MY_SYNTHS 34
#elif defined(MY_SYNTH_33)
#define TL_MY_SYNTHS 33
#elif defined(MY_SYNTH_32)
#define TL_MY_SYNTHS 32
#elif defined(MY_SYNTH_31)
#define TL_MY_SYNTHS 31
#elif defined(MY_SYNTH_30)
#define TL_MY_SYNTHS 30
#elif defined(MY_SYNTH_29)
#define TL_MY_SYNTHS 29
#elif defined(MY_SYNTH_28)
#define TL_MY_SYNTHS 28
#elif defined(MY_SYNTH_27)
#define TL_MY_SYNTHS 27
#elif defined(MY_SYNTH_26)
#define TL_MY_SYNTHS 26
#elif defined(MY_SYNTH_25)
#define TL_MY_SYNTHS 25
#elif defined(MY_SYNTH_24)
#define TL_MY_SYNTHS 24
#elif defined(MY_SYNTH_23)
#define TL_MY_SYNTHS 23
#elif defined(MY_SYNTH_22)
#define TL_MY_SYNTHS 22
#elif defined(MY_SYNTH_21)
#define TL_MY_SYNTHS 21
#elif defined(MY_SYNTH_20)
#define TL_MY_SYNTHS 20
#elif defined(MY_SYNTH_19)
#define TL_MY_SYNTHS 19
#elif defined(MY_SYNTH_18)
#define TL_MY_SYNTHS 18
#elif defined(MY_SYNTH_17)
#define TL_MY_SYNTHS 17
#elif defined(MY_SYNTH_16)
#define TL_MY_SYNTHS 16
#elif defined(MY_SYNTH_15)
#define TL_MY_SYNTHS 15
#elif defined(MY_SYNTH_14)
#define TL_MY_SYNTHS 14
#elif defined(MY_SYNTH_13)
#define TL_MY_SYNTHS 13
#elif defined(MY_SYNTH_12)
#define TL_MY_SYNTHS 12
#elif defined(MY_SYNTH_11)
#define TL_MY_SYNTHS 11
#elif defined(MY_SYNTH_10)
#define TL_MY_SYNTHS 10
#elif defined(MY_SYNTH_9)
#define TL_MY_SYNTHS 9
#elif defined(MY_SYNTH_8)
#define TL_MY_SYNTHS 8
#elif defined(MY_SYNTH_7)
#define TL_MY_SYNTHS 7
#elif defined(MY_SYNTH_6)
#define TL_MY_SYNTHS 6
#elif defined(MY_SYNTH_5)
#define TL_MY_SYNTHS 5
#elif defined(MY_SYNTH_4)
#define TL_MY_SYNTHS 4
#elif defined(MY_SYNTH_3)
#define TL_MY_SYNTHS 3
#elif defined(MY_SYNTH_2)
#define TL_MY_SYNTHS 2
#elif defined(MY_SYNTH_1)
#define TL_MY_SYNTHS 1
#else
#error "my-settings.h has no MY_SYNTH_1"
#endif

namespace tl {

// A MY_SYNTH_n line: the engine by its place in the Tracker's Model list (as CE picks a new project's
// synths) or by name, and its voices.
struct MySynth {
    constexpr MySynth(int modelPlace, int voiceCount) : engine(nullptr), place(modelPlace), voices(voiceCount) {}
    constexpr MySynth(const char* name, int voiceCount) : engine(name), place(0), voices(voiceCount) {}
    const char* engine;  // nullptr: by place
    int place;           // 1 = the first engine in the Tracker's Model list (CE's Synth::synthTypes order)
    int voices;          // 0: off
};

// What a new project's synths start with, in order.
constexpr MySynth kMySynths[] = {
    {MY_SYNTH_1},
#if TL_MY_SYNTHS > 1
    {MY_SYNTH_2},
#endif
#if TL_MY_SYNTHS > 2
    {MY_SYNTH_3},
#endif
#if TL_MY_SYNTHS > 3
    {MY_SYNTH_4},
#endif
#if TL_MY_SYNTHS > 4
    {MY_SYNTH_5},
#endif
#if TL_MY_SYNTHS > 5
    {MY_SYNTH_6},
#endif
#if TL_MY_SYNTHS > 6
    {MY_SYNTH_7},
#endif
#if TL_MY_SYNTHS > 7
    {MY_SYNTH_8},
#endif
#if TL_MY_SYNTHS > 8
    {MY_SYNTH_9},
#endif
#if TL_MY_SYNTHS > 9
    {MY_SYNTH_10},
#endif
#if TL_MY_SYNTHS > 10
    {MY_SYNTH_11},
#endif
#if TL_MY_SYNTHS > 11
    {MY_SYNTH_12},
#endif
#if TL_MY_SYNTHS > 12
    {MY_SYNTH_13},
#endif
#if TL_MY_SYNTHS > 13
    {MY_SYNTH_14},
#endif
#if TL_MY_SYNTHS > 14
    {MY_SYNTH_15},
#endif
#if TL_MY_SYNTHS > 15
    {MY_SYNTH_16},
#endif
#if TL_MY_SYNTHS > 16
    {MY_SYNTH_17},
#endif
#if TL_MY_SYNTHS > 17
    {MY_SYNTH_18},
#endif
#if TL_MY_SYNTHS > 18
    {MY_SYNTH_19},
#endif
#if TL_MY_SYNTHS > 19
    {MY_SYNTH_20},
#endif
#if TL_MY_SYNTHS > 20
    {MY_SYNTH_21},
#endif
#if TL_MY_SYNTHS > 21
    {MY_SYNTH_22},
#endif
#if TL_MY_SYNTHS > 22
    {MY_SYNTH_23},
#endif
#if TL_MY_SYNTHS > 23
    {MY_SYNTH_24},
#endif
#if TL_MY_SYNTHS > 24
    {MY_SYNTH_25},
#endif
#if TL_MY_SYNTHS > 25
    {MY_SYNTH_26},
#endif
#if TL_MY_SYNTHS > 26
    {MY_SYNTH_27},
#endif
#if TL_MY_SYNTHS > 27
    {MY_SYNTH_28},
#endif
#if TL_MY_SYNTHS > 28
    {MY_SYNTH_29},
#endif
#if TL_MY_SYNTHS > 29
    {MY_SYNTH_30},
#endif
#if TL_MY_SYNTHS > 30
    {MY_SYNTH_31},
#endif
#if TL_MY_SYNTHS > 31
    {MY_SYNTH_32},
#endif
#if TL_MY_SYNTHS > 32
    {MY_SYNTH_33},
#endif
#if TL_MY_SYNTHS > 33
    {MY_SYNTH_34},
#endif
#if TL_MY_SYNTHS > 34
    {MY_SYNTH_35},
#endif
#if TL_MY_SYNTHS > 35
    {MY_SYNTH_36},
#endif
#if TL_MY_SYNTHS > 36
    {MY_SYNTH_37},
#endif
#if TL_MY_SYNTHS > 37
    {MY_SYNTH_38},
#endif
#if TL_MY_SYNTHS > 38
    {MY_SYNTH_39},
#endif
#if TL_MY_SYNTHS > 39
    {MY_SYNTH_40},
#endif
#if TL_MY_SYNTHS > 40
    {MY_SYNTH_41},
#endif
#if TL_MY_SYNTHS > 41
    {MY_SYNTH_42},
#endif
#if TL_MY_SYNTHS > 42
    {MY_SYNTH_43},
#endif
#if TL_MY_SYNTHS > 43
    {MY_SYNTH_44},
#endif
#if TL_MY_SYNTHS > 44
    {MY_SYNTH_45},
#endif
#if TL_MY_SYNTHS > 45
    {MY_SYNTH_46},
#endif
#if TL_MY_SYNTHS > 46
    {MY_SYNTH_47},
#endif
#if TL_MY_SYNTHS > 47
    {MY_SYNTH_48},
#endif
#if TL_MY_SYNTHS > 48
    {MY_SYNTH_49},
#endif
#if TL_MY_SYNTHS > 49
    {MY_SYNTH_50},
#endif
#if TL_MY_SYNTHS > 50
    {MY_SYNTH_51},
#endif
#if TL_MY_SYNTHS > 51
    {MY_SYNTH_52},
#endif
#if TL_MY_SYNTHS > 52
    {MY_SYNTH_53},
#endif
#if TL_MY_SYNTHS > 53
    {MY_SYNTH_54},
#endif
#if TL_MY_SYNTHS > 54
    {MY_SYNTH_55},
#endif
#if TL_MY_SYNTHS > 55
    {MY_SYNTH_56},
#endif
#if TL_MY_SYNTHS > 56
    {MY_SYNTH_57},
#endif
#if TL_MY_SYNTHS > 57
    {MY_SYNTH_58},
#endif
#if TL_MY_SYNTHS > 58
    {MY_SYNTH_59},
#endif
#if TL_MY_SYNTHS > 59
    {MY_SYNTH_60},
#endif
#if TL_MY_SYNTHS > 60
    {MY_SYNTH_61},
#endif
#if TL_MY_SYNTHS > 61
    {MY_SYNTH_62},
#endif
#if TL_MY_SYNTHS > 62
    {MY_SYNTH_63},
#endif
#if TL_MY_SYNTHS > 63
    {MY_SYNTH_64},
#endif
#if TL_MY_SYNTHS > 64
    {MY_SYNTH_65},
#endif
#if TL_MY_SYNTHS > 65
    {MY_SYNTH_66},
#endif
#if TL_MY_SYNTHS > 66
    {MY_SYNTH_67},
#endif
#if TL_MY_SYNTHS > 67
    {MY_SYNTH_68},
#endif
#if TL_MY_SYNTHS > 68
    {MY_SYNTH_69},
#endif
#if TL_MY_SYNTHS > 69
    {MY_SYNTH_70},
#endif
#if TL_MY_SYNTHS > 70
    {MY_SYNTH_71},
#endif
#if TL_MY_SYNTHS > 71
    {MY_SYNTH_72},
#endif
#if TL_MY_SYNTHS > 72
    {MY_SYNTH_73},
#endif
#if TL_MY_SYNTHS > 73
    {MY_SYNTH_74},
#endif
#if TL_MY_SYNTHS > 74
    {MY_SYNTH_75},
#endif
#if TL_MY_SYNTHS > 75
    {MY_SYNTH_76},
#endif
#if TL_MY_SYNTHS > 76
    {MY_SYNTH_77},
#endif
#if TL_MY_SYNTHS > 77
    {MY_SYNTH_78},
#endif
#if TL_MY_SYNTHS > 78
    {MY_SYNTH_79},
#endif
#if TL_MY_SYNTHS > 79
    {MY_SYNTH_80},
#endif
#if TL_MY_SYNTHS > 80
    {MY_SYNTH_81},
#endif
#if TL_MY_SYNTHS > 81
    {MY_SYNTH_82},
#endif
#if TL_MY_SYNTHS > 82
    {MY_SYNTH_83},
#endif
#if TL_MY_SYNTHS > 83
    {MY_SYNTH_84},
#endif
#if TL_MY_SYNTHS > 84
    {MY_SYNTH_85},
#endif
#if TL_MY_SYNTHS > 85
    {MY_SYNTH_86},
#endif
#if TL_MY_SYNTHS > 86
    {MY_SYNTH_87},
#endif
#if TL_MY_SYNTHS > 87
    {MY_SYNTH_88},
#endif
#if TL_MY_SYNTHS > 88
    {MY_SYNTH_89},
#endif
#if TL_MY_SYNTHS > 89
    {MY_SYNTH_90},
#endif
#if TL_MY_SYNTHS > 90
    {MY_SYNTH_91},
#endif
#if TL_MY_SYNTHS > 91
    {MY_SYNTH_92},
#endif
#if TL_MY_SYNTHS > 92
    {MY_SYNTH_93},
#endif
#if TL_MY_SYNTHS > 93
    {MY_SYNTH_94},
#endif
#if TL_MY_SYNTHS > 94
    {MY_SYNTH_95},
#endif
#if TL_MY_SYNTHS > 95
    {MY_SYNTH_96},
#endif
#if TL_MY_SYNTHS > 96
    {MY_SYNTH_97},
#endif
#if TL_MY_SYNTHS > 97
    {MY_SYNTH_98},
#endif
#if TL_MY_SYNTHS > 98
    {MY_SYNTH_99},
#endif
};
constexpr int kMySynthCount = TL_MY_SYNTHS;
constexpr int kMyVoicesPerSynth = MY_VOICES_PER_SYNTH;  // the most one synth can have
constexpr int kMyTotalVoices = MY_TOTAL_VOICES;         // over all synths

}  // namespace tl
