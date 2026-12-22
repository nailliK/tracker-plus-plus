// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Mods' buttons on the Pattern screen. Page 3 of the bottom bar has free buttons, and a page 4 holds the overflow
// and Live mode's button; the buttons of the mods that are on take them in list order, so a button's place depends
// on which mods are on (Live's doesn't). They work in edit mode, like the other editing buttons, and are
// greyed out otherwise. A button with a hold function works in every mode, like Name.

#ifndef MODS_MODSPATTERNBUTTONS_H_
#define MODS_MODSPATTERNBUTTONS_H_

#include "mods.h"

#if MT_MODS

namespace mods
{

struct PatternButton
{
    Mod mod;
    const char* text;
    void (*press)();
    void (*hold)(uint8_t state) = nullptr; // a button that's held, instead of press
    const char* (*text2)() = nullptr;      // its second line
};

// Page 3's free buttons: CE binds 0 and 1 (Name) and 7 (More).
constexpr uint8_t kPatternButtonFirst = 2;
constexpr uint8_t kPatternButtonSlots = 5;
// Page 4's: the buttons past page 3's five, from button 0 up to Live's. The page exists when it has a button.
constexpr uint8_t kPatternOverflowSlots = 6;
// Page 4's button left of CE's More: always Live's place, whatever other mods are on, and empty while its switch is
// off. Not in the list, as Live mode is device-wide: liveOn(), not on(). A hold button, so it works in every mode.
constexpr uint8_t kPatternLiveSlot = 6;
constexpr uint8_t kPatternPage4Slots = kPatternLiveSlot + 1;

// The n-th button of the list whose mod is on, or nullptr past the last. An entry with
// neither function is skipped, so a list is never empty in a build without its mods.
inline const PatternButton* nthPatternButton(const PatternButton* list, size_t count, size_t n)
{
    for (size_t i = 0; i < count; i++)
    {
        if ((list[i].press != nullptr || list[i].hold != nullptr) && on(list[i].mod))
        {
            if (n == 0)
            {
                return &list[i];
            }
            n--;
        }
    }
    return nullptr;
}

// The Pattern screen's list (fPatternEdit.cpp): nthPatternButton of it.
const PatternButton* patternEditorButton(size_t n);

// Live's button while its switch is on, else nullptr (fPatternEdit.cpp).
const PatternButton* patternEditorLiveButton();

// Page 4's button in slot (0 to kPatternPage4Slots - 1), or nullptr: the list's after page 3's five, and Live's.
inline const PatternButton* patternEditorPage4Button(uint8_t slot)
{
    if (slot == kPatternLiveSlot)
    {
        return patternEditorLiveButton();
    }
    return slot < kPatternOverflowSlots ? patternEditorButton(kPatternButtonSlots + slot) : nullptr;
}

} // namespace mods

#endif // MT_MODS

#endif /* MODS_MODSPATTERNBUTTONS_H_ */
