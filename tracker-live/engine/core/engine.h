// Tracker Cycles. Copyright (C) 2026 CyopStudio and Tracker Cycles contributors.
// GPL-3.0-or-later, with an additional permission for Polyend Tracker CE (tidal/LICENSE).
// Query engine (plan step 2): a checked code tree -> events over a time
// span, like Tidal's queryArc. Portable, no heap: events live in a fixed
// arena, closures for higher-order functions live on the C stack.
//
// Semantics are implemented from Tidal's documented behaviour and checked
// against golden/expected.txt (captured from real Tidal 1.10.3); no Tidal
// source is translated (CLAUDE.md "Licensing").
#pragma once
#include <stddef.h>
#include <stdint.h>

#include "qtime.h"
#include "tree.h"

namespace tc {

// ---- values ------------------------------------------------------------------
constexpr uint16_t kEngineStr = 0xFF00;  // strings owned by the engine ("c")
enum class VT : uint8_t { None, Str, Num, Bool };

// 12 bytes. Numbers stay exact rationals while they can (time arguments
// need that); otherwise float, which is also what OSC sends.
struct Val {
    VT t = VT::None;
    bool exact = false;  // Num: q holds the exact value, else fl
    int16_t idx = -1;    // Str: sample index ("bd:3"), -1 = none
    union {
        Q q;             // Num (exact) / Bool (0 or 1 in q.n)
        float fl;        // Num (inexact)
        uint16_t str;    // Str: Program string id, or kEngineStr + i
    };
    constexpr Val() : q{0, 1} {}
};
inline float num(const Val& v) {
    return v.t != VT::Num ? 0.0f : v.exact ? (float)v.q.n / (float)v.q.d : v.fl;
}

// Output controls (SuperDirt names). Key = index into this table.
struct ControlDef {
    const char* name;  // key sent to SuperDirt, e.g. "hcutoff"
    char tag;          // value type: s string, f double, n note, i int
};
int controlCount();
const ControlDef& controlDef(int key);
int controlKey(const char* name);  // -1 if unknown

// Source steps (editor highlighting, like Pulsar's): each event keeps the
// ids of the mini-notation atoms that made it (words, numbers, notes,
// chords, booleans, `a .. b` ranges); combining patterns (`#`, `|+`,
// struct, ...) joins both sides' ids, at most kMaxSrc. Host builds only
// for now (+8 B per arena event); the device sets TC_EVENT_SRC 0 until its
// editor (plan 4d) uses it.
#ifndef TC_EVENT_SRC
#if defined(__arm__)
#define TC_EVENT_SRC 0
#else
#define TC_EVENT_SRC 1
#endif
#endif
constexpr int kMaxSrc = 4;
// The node kinds events name as their source steps, and those of the tree
// at `root` in preorder (at most `cap`; returns how many). A block and its
// copy (Scheduler::evaluate) list their steps in the same order, so step k
// of one is step k of the other.
bool isStepAtom(Kind k);
int atomOrder(const Program& p, uint16_t root, uint16_t* out, int cap);

// Events of control patterns carry a small map; others a single value.
// A control value is a float or a string id (8 bytes per entry).
constexpr int kMaxCtl = 20;
struct Ctl {
    uint8_t key;
    char tag;      // s f n i (usually controlDef(key).tag; "n" from "bd:3" is f)
    uint16_t str;  // tag 's'
    float f;       // other tags
};

struct Event {
    Arc whole;          // valid if hasWhole
    Arc part;
    bool hasWhole = true;
    bool isMap = false;
    Val v;              // !isMap
    uint8_t nctl = 0;   // isMap
    Ctl ctl[kMaxCtl];
#if TC_EVENT_SRC
    uint8_t nsrc = 0;   // mini-notation steps that made this event (node ids)
    uint16_t src[kMaxSrc];
#endif
};

// ---- engine ------------------------------------------------------------------
// Events alive during one query (all intermediate results included) live
// in an arena of slim internal events (Ev); their control maps sit in a pool
// of Ctl entries, and withParam's values in a stack of ParamVal. A query that
// needs more fails with "too many events", and the scheduler should retry with
// a smaller window. The host gives the memory (engineUseMemory); it is always
// written before being read, so it may be raw storage that nothing constructs
// (e.g. SDRAM on the device, before main has set it up).

// Internal event: control maps live out of line in the pool (copy on write,
// bump-allocated, reset per query), so moving and copying events is cheap.
struct Ev {
    Arc whole;  // valid if hasWhole
    Arc part;
    bool hasWhole = true;
    bool isMap = false;
    uint8_t nctl = 0;    // isMap: entries at ctlAt in the pool
#if TC_EVENT_SRC
    uint8_t nsrc = 0;    // source atoms
#endif
    uint16_t ctlAt = 0;
#if TC_EVENT_SRC
    uint16_t src[kMaxSrc];
#endif
    Val v;               // !isMap
};
// withParam's values, moved out of the arena so results land in place
struct ParamVal {
    Val v;
    Arc part;
    bool isMap;
};
// Bytes of memory for `events` arena events, `ctls` control entries and `params` parameter values, each part
// 8-byte aligned from an 8-byte aligned start.
constexpr int engineMemoryBytes(int events, int ctls, int params) {
    return (events * (int)sizeof(Ev) + 7) / 8 * 8 + (ctls * (int)sizeof(Ctl) + 7) / 8 * 8 + params * (int)sizeof(ParamVal);
}
// An entry of the function table: what a library id does when a pattern calls it.
enum class Fn : uint8_t;
enum class NumOp : uint8_t;
enum class Side : uint8_t;
struct FnInfo {
    Fn fn;
    NumOp nop;
    Side side;
    int8_t key;  // Control: output key
    float prob;  // Sometimes: fixed probability
};
// Bytes of the function table's memory, one entry per library id: engineUseMemory()'s `fnInfo`.
constexpr size_t kFnInfoBytes = 256 * sizeof(FnInfo);
// Queries use this memory from now on: `storage` (8-byte aligned, engineMemoryBytes(events, ctls, params) bytes)
// and `fnInfo` (8-byte aligned, kFnInfoBytes), which this fills. Until both are given every query fails.
void engineUseMemory(void* storage, int events, int ctls, int params, void* fnInfo);
int engineEventCapacity();  // of the memory given
int engineCtlCapacity();
constexpr int kMaxEvalDepth = 64;

// Query expression `expr` of a checked program over `arc`. Returns the
// number of events written to `out` (at most `cap`), or -1 with `err` set
// (unsupported function, arena full, time overflow, ...).
int queryPattern(const Program& p, uint16_t expr, Arc arc, Event* out, int cap, Error& err);
// qtrigger / trigger: the cycle at which the queried block took effect (the
// scheduler sets it per slot before querying; 0 elsewhere)
void setQueryTrigger(Q cycle);
// From now on a query fails ("the pattern takes too much work") once clockUs() (microseconds, wrapping) is past
// deadlineUs: it looks at the clock each time it asks a pattern for events, or looks through a cycle or a piece for
// one. Work that makes no events has no other end, as it fills no arena. nullptr: no end (the default).
void setQueryDeadline(uint32_t (*clockUs)(), uint32_t deadlineUs);

// Render a value for tests / debugging ("bd", "3.5", "t").
int formatVal(const Program& p, const Val& v, char* buf, int cap);
int formatCtl(const Program& p, const Ctl& c, char* buf, int cap);

// Highest arena use since the last reset. Returned events (Event) are
// self-contained copies.
int engineHighWater();
void engineResetStats();
int engineCtlHighWater();  // control pool use since engineResetStats()
// Lowest stack address reached by the evaluator since engineResetMinStack()
// (only tracked with -DTC_TRACK_STACK; else UINTPTR_MAX).
uintptr_t engineMinStack();
void engineResetMinStack();

}  // namespace tc
