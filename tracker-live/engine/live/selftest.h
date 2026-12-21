// SPDX-License-Identifier: GPL-3.0-or-later
// Patterns the firmware evaluates at start-up, on the 32 KB stack it gives the engine. If either
// fails or overflows, Live mode stays off. docs/firmware-notes.md ("Memory") says why [1] is there.
#pragma once

namespace tl {

constexpr int kSelfTestPatternCount = 2;

constexpr const char* kSelfTestPatterns[kSelfTestPatternCount] = {
    // a plain pattern
    "d1 $ every 2 (fast 2) $ s \"bd*2 [sn bd] sn\"",
    // the deepest stack: a chord with eight patterned modifiers in six groups, inside arp inside three
    // wrappers; the evaluator used 22.7 KB of stack for it on a Mac (-DTC_TRACK_STACK)
    "d1 $ every 2 (fast 2) $ every 3 rev $ off 0.25 (|+ n 12) $ arp \"<up down>\" $ "
    "n \"c'<maj min>'<[4 5] 6>'[i ii]'<o [o o]>'<d1 d2>'[5 <6 7>]'<i i>'<3 [4 5]>\" "
    "# s \"bd\" # gain \"<1 0.5>\"",
};

}  // namespace tl
