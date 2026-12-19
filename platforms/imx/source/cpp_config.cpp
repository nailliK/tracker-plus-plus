// Copyright (c) 2026 Polyend Tracker Community Edition Contributors
// SPDX-License-Identifier: MIT
//
// Minimal embedded C++ runtime hooks:
// - Global new/delete operators delegating to malloc/free
// - No-op __aeabi_atexit stub (firmware never exits)
// - Minimal __verbose_terminate_handler to avoid pulling in demangling/stdio

#include <cstddef>
#include <cstdlib>


// MT: core/mods/coldHeap.h, in a build that has it. Weak, not a switch: this folder is compiled with
// none of the defines that modsBuild.h goes by.
namespace mods
{
namespace coldheap
{
extern __attribute__((weak)) volatile int depth;
__attribute__((weak)) void* alloc(std::size_t size);
__attribute__((weak)) bool release(void* ptr);
} // namespace coldheap
} // namespace mods

void* operator new(std::size_t size)
{
// MT: a synth patch's description, in SDRAM (core/mods/coldHeap.h)
    if (mods::coldheap::alloc != nullptr && mods::coldheap::depth != 0)
    {
        if (void* ptr = mods::coldheap::alloc(size))
        {
            return ptr;
        }
    }
    return std::malloc(size);
}

void* operator new[](std::size_t size)
{
    return operator new(size); // MT: was malloc
}

void operator delete(void* ptr) noexcept
{
    // MT:
    if (mods::coldheap::release != nullptr && mods::coldheap::release(ptr))
    {
        return;
    }
    std::free(ptr);
}

void operator delete[](void* ptr) noexcept
{
    operator delete(ptr); // MT: was free
}

extern "C" int __aeabi_atexit(void* /*object*/, void (*/*destructor*/)(void*), void* /*dso_handle*/)
{
    return 0;
}

#ifdef CPP_NO_HEAP
extern "C" void* malloc(std::size_t)
{
    return nullptr;
}

extern "C" void free(void*)
{
}
#endif

#ifndef CPP_USE_CPPLIBRARY_TERMINATE_HANDLER
namespace __gnu_cxx
{
void __verbose_terminate_handler()
{
    for (;;)
    {
    }
}
} // namespace __gnu_cxx
#endif
