// Modular-Trackular mods. SPDX-License-Identifier: MIT
#include "coldHeap.h"

#include <cstdio>
#include <cstring>
#include <random>
#include <vector>

using namespace mods::coldheap;

namespace
{
int checks = 0, failures = 0;
void check(bool ok, const char* what)
{
    checks++;
    if (!ok)
    {
        failures++;
        printf("FAIL %s\n", what);
    }
}
} // namespace

int main()
{
    struct Block { uint8_t* at; size_t size; uint8_t fill; };
    std::vector<Block> live;
    std::mt19937 random(1);
    size_t refused = 0;
    bool whole = true, aligned = true;
    auto drop = [&](size_t i) {
        for (size_t k = 0; k < live[i].size; k++)
        {
            whole = whole && live[i].at[k] == live[i].fill;
        }
        check(release(live[i].at), "its own block is taken back");
        live[i] = live.back();
        live.pop_back();
    };
    for (int step = 0; step < 200000; step++)
    {
        if (live.empty() || random() % 100 < (step % 20000 < 10000 ? 60u : 40u))
        {
            const size_t size = random() % 20 == 0 ? random() % 6000 : random() % 120;
            auto* at = static_cast<uint8_t*>(alloc(size));
            if (at == nullptr)
            {
                refused++;
                drop(random() % live.size());
                continue;
            }
            aligned = aligned && reinterpret_cast<uintptr_t>(at) % 8 == 0;
            const auto fill = static_cast<uint8_t>(random());
            memset(at, fill, size);
            live.push_back({ at, size, fill });
        }
        else
        {
            drop(random() % live.size());
        }
    }
    check(whole, "no block written by another");
    check(aligned, "8-byte aligned");
    check(refused > 0, "a full pool refuses");
    while (!live.empty())
    {
        drop(0);
    }
    check(whole && used() == 0, "all given back");
    void* all = alloc(kSize - 8);
    check(all != nullptr, "and the pool is one block again");
    release(all);
    int other = 0;
    check(!release(&other) && !release(nullptr), "a pointer from elsewhere is refused");
    check(alloc(kSize) == nullptr && alloc(~size_t{ 0 }) == nullptr, "too much is refused");
    printf("%d checks, %d failures\n", checks, failures);
    return failures != 0;
}
