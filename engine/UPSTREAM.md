# Upstream

The files under `engine/` come from Tracker Cycles (`tidal/`).

- Commit: 95f6ba071f540d14299ebb8e7f0c740bdf3afb57
- License: GPL-3.0-or-later, with an additional permission for Polyend Tracker CE
  (`engine/LICENSE`, `engine/COPYING`). Copyright notices in the files are unchanged.

## What was copied

- `core/`: `tidal/core` without `bench.*` and `edit_bench.*`
- `golden/`: the `.txt` test data of `tidal/golden` (not the capture and compare scripts)
- `tests/`: `golden.h`, `test_core.cpp`, `test_scheduler.cpp`, `test_mapping.cpp`

`make test-engine` ends with `11419 passed, 0 failed` at the vendoring commit (11430 after the
block-splitting change below, which adds eleven checks in `test_core.cpp`; the rest are in `test_live.cpp`).

## Changes

Every change to a vendored file is listed here.

- `tests/test_core.cpp`: removed `testEditorModel` and `testWavParse` (declarations and calls);
  their test files are not vendored.
- `core/parse.h`, `core/parse.cpp`: added `BlockSpan` and `splitBlocks`. The line loop of `parseFile`
  moved into a static scanner `nextBlock`; `splitBlocks` and `parseFile` both use it, so there is one
  implementation. `parseFile` still parses each statement as soon as it is found (same errors in the
  same order, same "too many blocks" check, which counts only dN blocks) and keeps no block list.
- `tests/test_core.cpp`: added `testSplitBlocks`.
- `core/tree.h`, `core/tree.cpp`: source ranges. Added `SrcRange`, `Program::setRanges`, `range` and
  `setRange`. `alloc` resets a node's range, `copyTree` copies ranges, and `rollback` makes the ranges
  of the nodes it restores from the journal unknown, all only when a table is set.
- `core/parse.cpp`: both parsers set the range of every node they make (`mark`). `modifiers` takes the
  start of its step, `ExprParser::next` keeps the end of the last token. Trees and errors are unchanged.
  `core/parse.h`: the comment on `base` mentions ranges.
- `core/scheduler.h`, `core/scheduler.cpp`: four lit steps per entry (`kLitSrc` was 2). `LitRecord`,
  still 16 bytes, has the duration in blocks, slot and step count in one byte, a `version`, and no
  `offset`. `evaluate` takes an optional `version`, kept per slot for the playing and the pending
  pattern and put in `Entry::pad[0]` when the entry is queued.
- `core/tree.h`, `core/tree.cpp`: `kMaxNodes` is 8192 (was 4096). Added `Program::reclaimStrings`
  (and the private `markStrings`); `intern` reuses the ids it blanked, except under an open checkpoint.
  `copyTree` from another program drops a note's spelling (it copied the other program's string id).
- `core/check.cpp`: only the comment on the checker's size, which follows `kMaxNodes`.
- `core/scheduler.h`, `core/scheduler.cpp`: a slot keeps the pattern that played before (`fallback`) and
  goes back to it when the current one fails. `fail` takes the whole `Error`, with its node, and `update`
  goes on with the slot in the same call. Added `trial`, `versions` (`SlotVersions`), `usesVersion` and
  `errorVersion`. `evaluate` reclaims strings and retries when the live program is full. The switch moved
  from `update` into `startNext`; the query, the halving rule and the onset test moved out of
  `queryWindow` into helpers that `trial` shares.
- `core/scheduler.h`: a `static_assert` that `kLitSrc` equals `kMaxSrc`. Comments: string ids in `Mapper`, the size
  of the `Scheduler` object, what a full live program does to a slot.
- `core/tree.h`: comments only, on `copyTree`, `setRanges` (a copied Program shares the table), `stringCount` and the
  size of the node pool.
- `tests/test_scheduler.cpp`: `testLit` reads the new `LitRecord` (no check of `offset`, which is gone).
- `tests/test_core.cpp`: calls `testLive`.
- Added, not upstream: `tests/test_live.cpp`, `tests/blocks_main.cpp` (the `blocks` tool), `Makefile` at the repo root.
