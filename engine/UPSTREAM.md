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
block-splitting change below, which adds eleven checks in `test_core.cpp`).

## Changes

Every change to a vendored file is listed here.

- `tests/test_core.cpp`: removed `testEditorModel` and `testWavParse` (declarations and calls);
  their test files are not vendored.
- `core/parse.h`, `core/parse.cpp`: added `BlockSpan` and `splitBlocks`. The line loop of `parseFile`
  moved into a static scanner `nextBlock`; `splitBlocks` and `parseFile` both use it, so there is one
  implementation. `parseFile` still parses each statement as soon as it is found (same errors in the
  same order, same "too many blocks" check, which counts only dN blocks) and keeps no block list.
- `tests/test_core.cpp`: added `testSplitBlocks`.
- Added, not upstream: `tests/blocks_main.cpp` (the `blocks` tool), `Makefile` at the repo root.
