# Upstream

The files under `engine/` come from Tracker Cycles (`tidal/`).

- Commit: 95f6ba071f540d14299ebb8e7f0c740bdf3afb57
- License: GPL-3.0-or-later, with an additional permission for Polyend Tracker CE
  (`engine/LICENSE`, `engine/COPYING`). Copyright notices in the files are unchanged.

## What was copied

- `core/`: `tidal/core` without `bench.*` and `edit_bench.*`
- `golden/`: the `.txt` test data of `tidal/golden` (not the capture and compare scripts)
- `tests/`: `golden.h`, `test_core.cpp`, `test_scheduler.cpp`, `test_mapping.cpp`

`make test-engine` ends with `11419 passed, 0 failed` at the vendoring commit.

## Changes

Every change to a vendored file is listed here.

- `tests/test_core.cpp`: removed `testEditorModel` and `testWavParse` (declarations and calls);
  their test files are not vendored.
