// SPDX-License-Identifier: GPL-3.0-or-later
// The engine's pools, made to fill the memory the host gives them: the checker and the function table, then the
// nodes of the two programs, their source ranges and the checker's terms, the query's events, their controls and
// parameter values. Upstream's sizes (Tracker Cycles: 4096 nodes, 1024 events, 8192 controls, 256 parameter values)
// set their proportions: per unit 16 nodes, 4 events, 32 controls and 1 parameter value. Node ids are 16 bits, so
// there are never more than tc::kMaxNodes nodes; what is left over then stays unused.
//
// Raw bytes, so nothing constructs it: it may sit where nothing may run before main (SDRAM on the device). Hand
// storage() to Runtime::init().
#pragma once
#include <stddef.h>
#include <stdint.h>

#include "check.h"
#include "engine.h"
#include "mysettings.h"
#include "runtime.h"
#include "server.h"
#include "tree.h"

namespace tl {

template <size_t kBytes>
struct Pools {
    static constexpr size_t kUnitNodes = 16, kUnitEvents = 4, kUnitCtls = 32, kUnitParams = 1;
    static constexpr size_t kNodeBytes = 2 * sizeof(tc::Node) + sizeof(tc::SrcRange) + sizeof(uint16_t);  // live, edit, range, term
    static constexpr size_t kEngineUnitBytes = (size_t)tc::engineMemoryBytes(kUnitEvents, kUnitCtls, kUnitParams);
    static constexpr size_t kUnitBytes = kUnitNodes * kNodeBytes + kEngineUnitBytes;
    static constexpr size_t kFixedBytes = tc::kCheckerBytes + tc::kFnInfoBytes;  // the checker and the function table
    static_assert(kBytes > kFixedBytes, "my-settings.h: MY_LIVE_MEMORY_KIB leaves the engine no room for its checker");
    static constexpr size_t kUnitsRoom = (kBytes - kFixedBytes) / kUnitBytes;
    static constexpr size_t kUnits = kUnitsRoom < tc::kMaxNodes / kUnitNodes ? kUnitsRoom : tc::kMaxNodes / kUnitNodes;
    static_assert(kUnits >= 1, "my-settings.h: MY_LIVE_MEMORY_KIB leaves the engine no room for patterns");

    static constexpr int kNodes = (int)(kUnits * kUnitNodes), kEvents = (int)(kUnits * kUnitEvents),
                         kCtls = (int)(kUnits * kUnitCtls), kParams = (int)(kUnits * kUnitParams);
    static constexpr size_t kEngineBytes = (size_t)tc::engineMemoryBytes(kEvents, kCtls, kParams);

    PoolStorage storage() {
        uint8_t* p = bytes;
        PoolStorage s;
        s.checker = p;
        p += tc::kCheckerBytes;
        s.fnInfo = p;
        p += tc::kFnInfoBytes;
        s.engine = p;
        p += kEngineBytes;
        s.live = reinterpret_cast<tc::Node*>(p);
        p += sizeof(tc::Node) * kNodes;
        s.edit = reinterpret_cast<tc::Node*>(p);
        p += sizeof(tc::Node) * kNodes;
        s.ranges = reinterpret_cast<tc::SrcRange*>(p);
        p += sizeof(tc::SrcRange) * kNodes;
        s.terms = reinterpret_cast<uint16_t*>(p);
        s.nodes = kNodes;
        s.events = kEvents;
        s.ctls = kCtls;
        s.params = kParams;
        return s;
    }

    static_assert(tc::kCheckerBytes % 8 == 0 && tc::kFnInfoBytes % 8 == 0 && kEngineBytes % alignof(tc::Node) == 0 &&
                      alignof(tc::Node) >= alignof(tc::SrcRange) &&
                      alignof(tc::SrcRange) >= alignof(uint16_t),
                  "each part starts aligned");
    alignas(8) uint8_t bytes[kFixedBytes + kEngineBytes + kNodes * kNodeBytes];
};

// The simulator's and the tests': MY_LIVE_MEMORY_KIB less the Runtime and the Server, as nothing else of theirs is in
// it. The firmware's block also holds its stack, the stack's guard and its host.
using SimPools = Pools<(size_t)MY_LIVE_MEMORY_KIB * 1024 - sizeof(Runtime) - sizeof(Server)>;

}  // namespace tl
