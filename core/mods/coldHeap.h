// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// A second heap, in SDRAM, for what a synth patch describes itself with: the names, ranges and editor
// layout of its parameters (Patch::Metadata), some 6 KB for each part. CE keeps them on the main heap,
// which had room for about seven parts' and not for the twelve this build once had. The six of
// MT_SYNTH_PARTS might fit it, with little to spare; they stay here. The values the voices
// play from stay on the main heap, in fast memory.
//
// PatchImpl::updateMetadata opens a Scope; operator new (cpp_config.cpp) takes from here while one is
// open, and operator delete gives back by address. CE can rebuild a description in the audio interrupt
// (a parameter that changes others), so alloc keeps interrupts off while it looks, and release is one
// write. Full: nullptr, and operator new takes from the main heap as before.

#ifndef MODS_COLDHEAP_H_
#define MODS_COLDHEAP_H_

#include <cstddef>
#include <cstdint>

// Not modsBuild.h's MT_HAS_MORESYNTHS: synth/ and platforms/ are compiled with PRODUCT_TRACKER_PLUS in
// place of core's PLATFORM_IMX, so it is 0 there. This is the same in all three (moresynths.cpp checks it).
#if (defined(PRODUCT_TRACKER_PLUS) || (defined(PLATFORM_IMX) && !defined(TRACKER_MINI))) &&     \
  !defined(MT_NO_MODS) && (!defined(MT_HAS_MORESYNTHS) || MT_HAS_MORESYNTHS)
#define MT_COLD_HEAP 1
#else
#define MT_COLD_HEAP 0
#endif

namespace mods
{
namespace coldheap
{

constexpr size_t kSize = 192 * 1024;

extern volatile int depth; // open Scopes

struct Scope
{
    Scope() { depth = depth + 1; }
    ~Scope() { depth = depth - 1; }
    Scope(const Scope&) = delete;
    Scope& operator=(const Scope&) = delete;
};

void* alloc(size_t size);      // 8-byte aligned, or nullptr
bool release(void* ptr);       // false: not from here
size_t used();                 // bytes taken, headers included

} // namespace coldheap
} // namespace mods

#endif // MODS_COLDHEAP_H_
