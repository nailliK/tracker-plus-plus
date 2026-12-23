// Tracker Cycles. Copyright (C) 2026 CyopStudio and Tracker Cycles contributors.
// GPL-3.0-or-later, with an additional permission for Polyend Tracker CE (tidal/LICENSE).
// Type checking and mini-notation atom refinement (spec 3 and 5.4).
#pragma once
#include <stddef.h>

#include "tree.h"
#include "types.h"

namespace tc {

// Node::type codes (compact; full types are recomputed by the checker when
// the editor needs them).
constexpr uint8_t kTyUnknown = 0;
constexpr uint8_t kTyPatBase = 1;   // 1 + Base -> Pat <Base>
constexpr uint8_t kTyFn = 8;
constexpr uint8_t kTyList = 9;
constexpr uint8_t kTyPatVar = 10;   // Pat a, a unresolved
constexpr uint8_t kTyTuple = 11;    // (a, b)
inline uint8_t tyPat(Base b) { return (uint8_t)(kTyPatBase + (int)b); }
const char* tyName(uint8_t code);

// The checker's state (check.cpp's Checker adds only its functions).
struct MiniRec {
    uint16_t node;
    uint16_t elem;
};
struct CheckerState {
    CheckerState(Program& prog, Error& e, uint16_t* terms) : p(prog), err(e), termOf(terms) {}
    Program& p;
    Error& err;
    TypePool pool;
    uint16_t* termOf;  // a term per node: checkUseMemory()
    uint16_t visited[kMaxBlockNodes * 2];
    int nvisited = 0;
    MiniRec minis[256];
    int nminis = 0;
    int holes = 0;
    char msg[96];
};
// Bytes of the checker's memory: checkUseMemory()'s `checker`, 8-byte aligned.
constexpr size_t kCheckerBytes = (sizeof(CheckerState) + 7) / 8 * 8;

// The checker's memory, caller storage: the checker itself (kCheckerBytes) and its table of terms, one per node,
// of `count` entries. A program with more nodes than that fails every check. Without them every check fails.
void checkUseMemory(void* checker, uint16_t* terms, int count);

// Check one block (slot) or the setcps expression. On success every node
// in it has a type code and mini atoms are refined (MWord -> MNote etc.).
// Holes are allowed; `holes` returns how many were found.
bool checkBlock(Program& p, int slot, Error& err, int* holes = nullptr);
bool checkBlockNode(Program& p, uint16_t block, Error& err, int* holes = nullptr);
bool checkCps(Program& p, Error& err);
// Check every block; stops at the first error.
bool checkProgram(Program& p, Error& err);

// Note-name helpers ("c", "cs5", "ef3"; c = c5 = 0)
bool parseNoteName(const char* s, int len, int& semitone);
// A chord modifier without its quote: "4" (Notes), "i", "ii", "i2" (Invert, n times), "o" (Open, n
// times), "d1" (Drop). False with the reason in `why` (may be null if cap is 0) if it is none.
struct ChordMod {
    enum Kind : uint8_t { Notes, Invert, Open, Drop } kind;
    int n;
};
bool parseChordMod(const char* s, ChordMod& out, char* why, int cap);

}  // namespace tc
