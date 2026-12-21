# tracker-live Editor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A nano-style terminal editor that live codes Tidal patterns on a Tracker+ over USB serial, complete and tested against a simulated Tracker.

**Architecture:** A Python/Textual app talks a line-based protocol over a serial port. The other end is `tracker-sim`, a C++ program that runs the real Tracker Cycles engine behind a virtual port. Everything the firmware will reuse (engine, voice allocation, runtime, protocol server) is portable C++ with no OS calls; only `sim/` touches the OS.

**Tech Stack:** Python 3.13 via `uv`, Textual 8.2, pyserial 3.5, pytest 9 + pytest-asyncio; C++17 with Apple clang and `make`.

**Spec:** `docs/superpowers/specs/2026-12-18-tracker-live-editor-design.md`

## Global Constraints

- Python: `requires-python = ">=3.13,<3.14"`; `textual>=8.2.8,<9`; `pyserial>=3.5,<4`. `asyncio_mode = "auto"` for pytest.
- C++17, `-Wall -Wextra`, no warnings in files we write. Portable code in `engine/` has no heap use after init, no OS calls, no exceptions: the firmware will compile it.
- Engine vendored from tracker-cycles commit `95f6ba071f540d14299ebb8e7f0c740bdf3afb57`. Vendored files keep their headers; new files carry `GPL-3.0-or-later`. Every change to a vendored file is listed in `engine/UPSTREAM.md`.
- `Node` stays 16 bytes, `Entry` stays 48 bytes, `LitRecord` stays 16 bytes.
- No synth count, track count or voice count is hard-coded in Python. They come from `hello`.
- Positions and lengths on the wire are UTF-8 bytes. Inside Python they are character offsets into the document.
- The music never stops because of a mistake in code, the editor or the cable.
- `^E` to reply on the simulator: under 50 ms. Lit steps: within 100 ms of the note log. Request timeout: 2 s. Reconnect attempt: every 1 s.
- Run Python tests with `uv run pytest`, engine tests with `make test-engine`.
- The clone for vendoring may be gone from the scratchpad. If so: `git clone https://github.com/CyopStudio/tracker-cycles` into a new empty directory outside this repo and check out the commit above.

## Review Focus

1. **Long sessions.** The engine stores every distinct name and chord it has seen and never frees them; after 256 it refuses all new ones. A two-hour set must keep evaluating. (Test in Task 6.)
2. **Text changing while a reply is in flight.** Typing between `^E` and the error must not put the cursor or the error mark in the wrong place. (Test in Task 13.)
3. **Mashing `^E`.** Ten presses in a second must end with the last text playing and no stuck markers. (Test in Task 13.)
4. **Pasted text with CRLF, tabs, curly quotes or emoji.** Blocks must still split the same way as the engine, and errors must point at the right character. (Tests in Tasks 2 and 4.)
5. **Awkward files:** no trailing newline, CRLF, not UTF-8, read-only, deleted while open. Text is never lost and the reason is shown. (Test in Task 15.)

## File Structure

```
pyproject.toml, Makefile, README.md, LICENSE
docs/protocol.md
src/tracker_live/
  document.py  protocol.py  link.py  session.py  complete.py  cli.py  simproc.py
  ui/code_area.py  ui/app.py  ui/screens.py  ui/popup.py
engine/UPSTREAM.md  engine/LICENSE  engine/COPYING
engine/core/        vendored tidal/core (without bench.* and edit_bench.*)
engine/golden/      vendored test data
engine/tests/       vendored tests plus ours
engine/live/        voices.{h,cpp}  runtime.{h,cpp}  server.{h,cpp}   (portable)
sim/                main.cpp  project.{h,cpp}  pty.{h,cpp}  default.project
tests/              Python tests, tests/blocks/*.tidal
```

---

### Task 1: Project and code area widget (the risky part first)

**Files:** Create `pyproject.toml`, `src/tracker_live/__init__.py`, `src/tracker_live/ui/__init__.py`, `src/tracker_live/ui/code_area.py`, `.gitignore` (`build/`, `.venv/`, `__pycache__/`), `LICENSE` (GPL-3.0 text, from the vendored `tidal/COPYING`). Test: `tests/test_code_area.py`.

**Interfaces:**
- Produces: `class CodeArea(TextArea)` with
  - `set_lit(ranges: list[tuple[int, int]]) -> None`, `set_error(range: tuple[int, int] | None) -> None`, `flash(start: int, end: int, ok: bool) -> None` (0.2 s)
  - `set_markers(markers: dict[int, tuple[str, str]]) -> None`: row to (text, CSS colour name)
  - `offset_to_location(offset: int) -> tuple[int, int]`, `location_to_offset(loc: tuple[int, int]) -> int`
  - Messages `CodeArea.Command(name: str)` with names `eval eval_all mute hush browse find cut save open help exit`

Known facts, checked against Textual 8.2.8:
- Overriding `get_line(line_index)` and calling `.stylize(...)` on the returned `Text` is the documented way to restyle a line.
- `refresh()` alone does not redraw the styling: `render_line` caches strips. Call `self._line_cache.clear()` first. Keep that private call in one method, `_restyle()`.
- `BINDINGS` in the subclass override TextArea's own `ctrl+a e k x u p c`.
- `ctrl+q` is Textual's quit. Rebind it to the `exit` command so it can't skip the save prompt.

- [ ] **Step 1: Write the failing tests** using `App.run_test(size=(60, 10))`:

```python
TEXT = 'd1 $ s "kick*4"\nabc'

async def test_lit_range_changes_background_and_clears():
    # cells(area, row) -> list of (char, bgcolor) from area.render_line(row)
    before = cells(area, 0)
    area.set_lit([(8, 12)])                       # the word kick
    await pilot.pause()
    lit = cells(area, 0)
    assert [i for i, (a, b) in enumerate(zip(before, lit)) if a != b] == [8, 9, 10, 11]
    area.set_lit([]); await pilot.pause()
    assert cells(area, 0) == before

async def test_marker_is_right_aligned_and_hidden_when_it_would_cover_code():
    area.set_markers({0: ("▶ playing", "green")}); await pilot.pause()
    assert text_of(area, 0).rstrip().endswith("▶ playing")
    area.text = "d1 $ " + "x" * 50; await pilot.pause()
    assert "playing" not in text_of(area, 0)

async def test_offsets_round_trip_across_lines_and_emoji():
    area.text = "a🎹b\ncd"
    assert area.offset_to_location(4) == (1, 0)
    assert all(area.location_to_offset(area.offset_to_location(i)) == i for i in range(7))

@pytest.mark.parametrize("key,name", [("ctrl+e","eval"),("ctrl+a","eval_all"),("ctrl+t","mute"),
    ("ctrl+k","hush"),("ctrl+p","browse"),("ctrl+f","find"),("ctrl+o","save"),("ctrl+r","open"),
    ("ctrl+g","help"),("ctrl+x","exit"),("ctrl+q","exit")])
async def test_keys_send_commands_and_leave_text_alone(key, name): ...
    # press key; assert received == [name] and area.text == TEXT

async def test_cut_takes_selection_or_whole_line():
    # ^U with "abc" selected removes it; with no selection on row 0 removes the line and its newline
```

- [ ] **Step 2:** Run `uv run pytest tests/test_code_area.py`. Expected: FAIL, no module `code_area`.
- [ ] **Step 3: Implement `CodeArea`.** Soft wrap off, line numbers off. Markers are overlaid in `render_line` by cropping the strip, never by changing the line's text. `^U` is handled inside the widget; the other commands are posted.
- [ ] **Step 4:** Run the tests. Expected: PASS. If lit styling can't be made to work, stop and report: the spec's fallback is highlighting whole blocks.
- [ ] **Step 5: Commit** `feat: code area with step highlighting and slot markers`

---

### Task 2: Splitting the document into blocks

**Files:** Create `src/tracker_live/document.py`. Test: `tests/test_document.py`.

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class Block:
    kind: Literal["pattern", "setcps", "hush", "synth", "other"]
    slot: int | None        # 1-based dN for patterns (also jumpMod / jumpIn)
    comment_start: int      # char offset; == start when there is no comment above
    start: int              # first char of the statement's first line
    end: int                # end of its last line, newline excluded
    body: str               # text[start:end]

@dataclass(frozen=True)
class SynthLine:
    slot: int; name: str; voices: int | None

def split_blocks(text: str) -> list[Block]
def block_at(blocks: list[Block], offset: int) -> Block | None
def last_patterns(blocks: list[Block]) -> list[Block]      # last block per dN, in document order
def parse_synth(body: str) -> SynthLine                     # ValueError with a message for the user
def fnv1a(body: str) -> int                                 # 32-bit, over UTF-8 bytes
def byte_to_char(body: str, byte: int) -> int               # a byte inside a character gives that character
```

- [ ] **Step 1: Write the failing tests:**

```python
def bodies(t): return [(b.kind, b.slot, b.body) for b in split_blocks(t)]

def test_blank_line_and_column_zero_both_split():
    assert bodies('d1 $ s "a"\n  # gain 1\nd2 $ s "b"\n\nsetcps 0.5\nhush') == [
        ("pattern", 1, 'd1 $ s "a"\n  # gain 1'), ("pattern", 2, 'd2 $ s "b"'),
        ("setcps", None, "setcps 0.5"), ("hush", None, "hush")]

def test_comment_belongs_below_only_after_a_blank_line():
    a, b = split_blocks('d1 $ s "a"\n-- x\n\n-- y\nd2 $ s "b"')
    assert a.body == 'd1 $ s "a"\n-- x'
    assert b.comment_start < b.start and b.body == 'd2 $ s "b"'

def test_jump_statements_and_d12():
    assert [b.slot for b in split_blocks('jumpMod 3 4 $ s "a"\njumpIn 2 1 $ s "a"\nd12 $ s "a"')] == [3, 2, 12]

def test_synth_starts_a_block():
    assert bodies('d1 $ s "a"\nsynth 4 "pad"')[1] == ("synth", None, 'synth 4 "pad"')

def test_whitespace_only_line_is_blank_and_tab_indent_continues():
    assert len(split_blocks('d1 $ s "a"\n \t \n# x')) == 2
    assert len(split_blocks('d1 $ s "a"\n\t# gain 1')) == 1

def test_block_at():
    t = 'd1 $ s "a"\n\n\nd2 $ s "b"'; bs = split_blocks(t)
    assert block_at(bs, 3).slot == 1 and block_at(bs, 11).slot == 1 and block_at(bs, 14).slot == 2
    assert block_at(split_blocks('\n\nd1 $ s "a"'), 0) is None

def test_fnv1a_vectors():
    assert (fnv1a(""), fnv1a("a"), fnv1a("foobar")) == (0x811C9DC5, 0xE40C292C, 0xBF9CF968)

def test_byte_to_char():
    assert [byte_to_char("a🎹b", i) for i in (0, 1, 3, 5, 6)] == [0, 1, 1, 2, 3]

def test_parse_synth():
    assert parse_synth('synth 4 "glasspad"') == SynthLine(4, "glasspad", None)
    assert parse_synth('synth 4 "fat/glasspad" 3') == SynthLine(4, "fat/glasspad", 3)
    for bad in ('synth "x"', 'synth 0 "x"', 'synth 4 x', 'synth 4 "x" 0', 'synth 4 "x" 2 2'):
        with pytest.raises(ValueError, match='synth 4 "name"'): parse_synth(bad)
```

- [ ] **Step 2:** Run `uv run pytest tests/test_document.py`. Expected: FAIL, no module.
- [ ] **Step 3: Implement.** Mirror `parseFile` in `tidal/core/parse.cpp:1009-1044`. Statement starts match by prefix, as there (`hushed` starts a block too). "Blank" means only space, `\t \r \v \f`. `\n` is the only line break: don't use `splitlines()`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: split documents into blocks`

---

### Task 3: Protocol definition and codec

**Files:** Create `docs/protocol.md`, `src/tracker_live/protocol.py`. Test: `tests/test_protocol.py`.

**Interfaces:**
- Produces `PROTOCOL_VERSION = 1` and:

```python
@dataclass(frozen=True)
class LitStep: slot: int; hash: int; start: int; end: int; at: int; dur: int
@dataclass(frozen=True)
class Message:
    kind: Literal["ok", "item", "err", "event"]
    id: int | None                 # None for events
    name: str                      # event type, else ""
    fields: dict[str, str]
    lit: tuple[LitStep, ...] = ()
def encode_request(id: int, command: str, *args: object, body: bytes | None = None) -> bytes
def parse_line(line: bytes) -> Message | None      # None: log output or a line that can't be parsed
```

`docs/protocol.md` defines exactly this (plus the spec's rules, copied in):

```
request   = id SP command *(SP arg) LF [body]        id: 1..2147483647
reply     = "@" id SP ("ok" / "item" / "err") *(SP key "=" value) LF
event     = "@!" SP type *(SP key "=" value) LF
value     = token without spaces / quoted            quoted escapes: \" \\ \n \xNN
max line  = 1024 bytes, max body = 4096 bytes

hello 1            ok proto=1 device="..." firmware="..." patterns=16 tracks=8 synths=8 voices=8 body=4096
list instruments   item i=0 kind=oneshot|loop|slice|granular|wavetable slices=0 name="bd_01" ... ok
list synths        item slot=1 engine="FAT" patch="Glass Pad" name="glass_pad" voices=4 ... ok
list patches       item engine="FAT" patch="Glass Pad" name="glass_pad" voices=8 ... ok
list functions     item name="fast" kind=fn|ctl|op sig="Pat Time -> Pat a -> Pat a" ... ok
eval LEN           ok slot=4 hash=9c1f02aa | ok cps=0.55
silence N | mute N on|off | unmute | hush | lit on|off         ok
synth N VOICES LEN ok                                           (then a synth event)
status             item slot=4 state=stopped|queued|playing hash=XXXXXXXX next=XXXXXXXX muted=0|1 [err="..."]
                   (only slots that are not empty) ... ok cps=0.55 load=12 now=MS
err                code=syntax|check|play|range|busy|version|timeout|toolong|unknown [pos=A:B] msg="..."

@! slot  n=4 state=.. hash=.. next=.. muted=.. [err="..." pos=A:B]
@! synth slot=4 ok=1 engine=".." patch=".." name=".." voices=4 | slot=4 ok=0 err=".."
@! library
@! warn  code=name|ignored|tracks|voices|load slot=N msg="..."
@! lit   now=MS steps=SLOT:HASH:START-END:AT:DUR[,...]
```

Notes to state there: `hash=00000000` means none. `AT`, `DUR`, `now` are milliseconds on a device clock that wraps at 2^32. `pos` is a byte range in the body. `synth N 0 LEN` keeps the slot's voice count, or gives 4 (or the engine's maximum) to a new slot. A `warn` with the same code, slot and message is sent at most once a second. USB ID of the real device: `16D0:1118` or `16D0:1119`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_encode():
    assert encode_request(17, "eval", body=b"d1 $ s \"a\"") == b'17 eval 10\nd1 $ s "a"'
    assert encode_request(2, "mute", 4, "on") == b"2 mute 4 on\n"
    assert encode_request(3, "synth", 4, 0, body=b"pad") == b"3 synth 4 0 3\npad"

def test_parse_quoted_fields():
    m = parse_line(rb'@18 err code=check pos=12:16 msg="say \"hi\" \\ \xc3\xa9"')
    assert (m.kind, m.id, m.fields["pos"], m.fields["msg"]) == ("err", 18, "12:16", 'say "hi" \\ é')

def test_parse_lit():
    m = parse_line(b"@! lit now=1000 steps=4:9c1f02aa:10-12:990:125,1:00000001:0-3:995:60")
    assert m.lit[0] == LitStep(4, 0x9C1F02AA, 10, 12, 990, 125) and len(m.lit) == 2

@pytest.mark.parametrize("junk", [b"", b"boot ok", b"@", b"@x ok", b"@5", b'@5 ok a="unterminated',
                                  b"@! lit now=1 steps=broken", b"\xff\xfe@5 ok", b"@ok storage on"])
def test_junk_is_ignored(junk): assert parse_line(junk) is None
```

- [ ] **Step 2:** Run `uv run pytest tests/test_protocol.py`. Expected: FAIL, no module.
- [ ] **Step 3:** Write `docs/protocol.md`, then implement the codec.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: protocol definition and codec`

---

### Task 4: Vendor the engine, and prove block splitting agrees

**Files:** Create `engine/` (see File Structure), `Makefile`, `engine/UPSTREAM.md`, `engine/tests/blocks_main.cpp`, `tests/blocks/*.tidal`, `tests/test_agreement.py`, `tests/conftest.py`. Modify `engine/core/parse.{h,cpp}`, `engine/tests/test_core.cpp`.

**Interfaces:**
- Produces, in `parse.h`:

```cpp
struct BlockSpan { int start, end, commentStart, commentEnd; };  // comment -1,-1 if none
int splitBlocks(const char* text, int len, BlockSpan* out, int cap);  // count, or -1 if over cap
```

- `make test-engine` builds and runs `build/engine_tests` from inside `engine/` (tests open `golden/...` relatively). `make blocks` builds `build/blocks FILE`, printing `start end` per block in bytes.
- `conftest.py`: session fixture `built(target: str) -> Path` that runs `make target` once.

- [ ] **Step 1:** Copy the files. Remove `testEditorModel` and `testWavParse` from `test_core.cpp` (those parts aren't vendored). Write `UPSTREAM.md` with the commit and a "Changes" list.
- [ ] **Step 2:** Run `make test-engine`. Expected: last line `N passed, 0 failed`. Record N in `UPSTREAM.md`. Fix only build problems here.
- [ ] **Step 3: Commit** `chore: vendor Tracker Cycles engine`
- [ ] **Step 4: Write the failing agreement test.** Fixture files: `basic`, `comments`, `no_trailing_newline`, `crlf`, `tabs`, `unicode` (curly quotes and emoji in comments and strings), `jumps`, `indented_start`, `only_comments`, `empty`. None contains `synth`, which is editor-only.

```python
@pytest.mark.parametrize("path", sorted(BLOCKS.glob("*.tidal")), ids=lambda p: p.stem)
def test_same_blocks_as_engine(path, built):
    text = path.read_bytes().decode()
    ours = [(len(text[:b.start].encode()), len(text[:b.end].encode())) for b in split_blocks(text)]
    out = subprocess.run([built("blocks"), path], capture_output=True, text=True, check=True).stdout
    assert ours == [tuple(map(int, l.split())) for l in out.splitlines()]
```

- [ ] **Step 5:** Run it. Expected: FAIL, no `blocks` target.
- [ ] **Step 6:** Move `parseFile`'s line loop into `splitBlocks` and make `parseFile` call it, so there is one implementation.
- [ ] **Step 7:** Run `make test-engine` and `uv run pytest tests/test_agreement.py`. Expected: both PASS. Where they disagree, change `document.py`, not the engine.
- [ ] **Step 8: Commit** `feat: engine exports block splitting; editor proven to agree`

---

### Task 5: Engine source ranges and four lit steps

**Files:** Modify `engine/core/tree.{h,cpp}`, `parse.cpp`, `scheduler.{h,cpp}`. Test: create `engine/tests/test_live.cpp` with `void testLive(int& pass, int& fail)`, called from `test_core.cpp`.

**Interfaces:**
- Produces:

```cpp
struct SrcRange { int32_t start, end; };            // bytes; {-1,-1} = unknown
void Program::setRanges(SrcRange* table);           // caller's, kMaxNodes entries; nullptr = off (default)
SrcRange Program::range(uint16_t node) const;       // {-1,-1} when off
bool Scheduler::evaluate(const Program& edit, int slot, Error& err,
                         uint16_t* liveRoot = nullptr, uint8_t version = 0);
// LitRecord { uint32_t block; uint16_t durBlocks; uint8_t slotAndCount; uint8_t version; uint16_t src[4]; }
//   slotAndCount = slot << 4 | steps used. Lit storage keeps 4 steps per entry.
```

- [ ] **Step 1: Write the failing tests** in `test_live.cpp`. With `T = d1 $ n "<0 3 7>" # s "pad*2" # gain 0.5`:
  - the node for word `pad` has the range of the text `pad`; `3` that of `3`; the `gain` function node that of `gain`
  - every node in the block other than `Block` itself has `0 <= start < end <= len`
  - for `d1 $ fast "x" $ s "a"`, `checkProgram` fails with `err.node != 0`, and its range lies inside the body
  - an event from `n "0" # s "pad" # gain "1" # pan "0.5"` gives a `LitRecord` with 4 steps used and the version passed to `evaluate`
  - `sizeof(Node) == 16`, `sizeof(Entry) == 48`, `sizeof(LitRecord) == 16`
- [ ] **Step 2:** Run `make test-engine`. Expected: compile failure on `SrcRange`.
- [ ] **Step 3: Implement.** Both parsers create nodes in one place each (`MiniParser::node`, `ExprParser::node`): record the start there and set the end when that node's parse function returns. `alloc()` resets a node's range when the table is on. `copyTree` copies ranges only if both programs have tables. To fit 16 bytes with four `uint16_t` steps, `LitRecord` stores the duration in blocks (saturating), packs slot and count into one byte and drops `offset`. Put the version in `Entry::pad[0]` after the sort has finished using it. Update the vendored lit tests for the new record and list that in `UPSTREAM.md`.
- [ ] **Step 4:** Run `make test-engine`. Expected: 0 failed.
- [ ] **Step 5: Commit** `feat(engine): source ranges and four lit steps per note`

---

### Task 6: Bad patterns never silence a slot; long sessions keep working

**Files:** Modify `engine/core/scheduler.{h,cpp}`, `tree.{h,cpp}`. Test: `engine/tests/test_live.cpp`.

**Interfaces:**
- Produces:

```cpp
bool Scheduler::trial(const Program& edit, int slot, Error& err);  // queries 4 cycles from the launch cycle
bool Scheduler::usesVersion(int slot, uint8_t version) const;      // playing, queued or kept as fallback
struct SlotVersions { bool playing, queued; uint8_t playingVersion, queuedVersion; };
SlotVersions Scheduler::versions(int slot) const;
int  Program::reclaimStrings(const uint16_t* roots, int n);        // frees unused strings, returns how many
// kMaxNodes: 4096 -> 8192
```

- [ ] **Step 1: Write the failing tests.** A recording `Voice` collects notes; time is advanced by `tick()` and `update()`.
  - **Trial:** `d1 $ n "c'mni7" # s "a"` parses and passes `checkProgram`; `trial` returns false, `err.msg` contains `chord`, and `edit.range(err.node)` covers `c'mni7`
  - **Trial is not too strict:** every case in `golden/engine_pass.txt` that queries without error passes `trial`
  - **Late failure:** play `s "a*4"`, then evaluate `n "<[0 1] [0 1] [0 1] [0 1] [0 1] c'mni7>" # s "a"` so that it starts on a cycle divisible by 6 (it then fails in its sixth cycle, past the trial). Notes of the new pattern play for 5 cycles, then `a*4` resumes **with no missing onset** and `error(slot)` is set
  - **Fallback also fails, or there is none:** the slot stops with an error; other slots are unaffected
  - **Hush, then nothing comes back:** after `hush()` or `silence()`, no fallback starts
  - **Long session:** evaluate 2000 blocks on slot 0, each with new names (`s "n<i>x <i>y"`) and a new chord spelling, while slot 1 plays `s "keep"`. Every evaluation succeeds, slot 1's notes never change, `liveNodes()` at the end is within 600 of its value after the tenth
- [ ] **Step 2:** Run `make test-engine`. Expected: compile failure on `trial`.
- [ ] **Step 3: Implement.**
  - `Slot` gains `fallback` (root), `playedOk`, and versions for `expr`, `next`, `fallback`. On a switch, the outgoing `expr` becomes the fallback if `playedOk` (at least one window queued), else the older fallback is kept and `expr` is freed.
  - `fail()` takes the whole `Error`, keeping its node. If there is a fallback, it becomes `expr` at once and queuing continues **from the window that failed**. Windows are queued about 250 ms ahead, so nothing is missed. A fallback is used once; it isn't its own fallback.
  - `trial` uses the same window sizes and halving rule as `queryWindow`, so a dense pattern that would play is not rejected.
  - `reclaimStrings` marks strings reachable from the roots and blanks the rest; ids never move. `intern` reuses blanks. `evaluate` calls it once, with all slots' roots, when `copyTree` fails, then retries. If it still fails, the error is returned and the old pattern keeps playing.
- [ ] **Step 4:** Run `make test-engine`. Expected: 0 failed.
- [ ] **Step 5: Commit** `feat(engine): trial run, fallback to last working pattern, string reuse`

---

### Task 7: Synths and macros in every pattern, no MIDI

**Files:** Modify `engine/core/tree.h`, `library.cpp`, `mapping.{h,cpp}`, `scheduler.{h,cpp}`, vendored tests. Test: `engine/tests/test_live.cpp`.

**Interfaces:**
- Produces:

```cpp
enum class EntryKind : uint8_t { Note = 0, Control = 1, Synth = 2 };   // Synth: chan = synth slot, 0-based
// TMod gains Macro1..Macro6 (0..65535 = 0..1), before Count
class TrackerHost { ...
    virtual int synthSlots() const { return 0; }
    virtual const char* synthName(int slot) const { return nullptr; }  // its sound name; nullptr = empty
};
struct SoundBindings { struct { char name[16]; int8_t synth; } item[16]; int count; };
void TrackerMapper::setBindings(int slot, uint8_t version, const SoundBindings* b);   // version < 8
void Mapper::begin(int slot, uint8_t version);
// MapWarnings gains: uint32_t ignored; char lastIgnored[16]; uint32_t clash; char lastClash[16];
int patchToken(const char* patch, char* out, int cap);   // sampleToken's rule, but strips only a ".patch" ending
constexpr int kMaxPendingOffs = 16;
```

- [ ] **Step 1: Write the failing tests.** Host: instruments `kick.wav`, `bass.wav`; 8 synth slots, slot 0 `bass`, slot 3 `glass_pad`.
  - `d1 $ s "syn4"` and `d12 $ s "glass_pad"` both give `EntryKind::Synth`, `chan == 3`, note 60
  - `n "c'min7"` on `syn4` gives 4 entries: 60, 63, 67, 70
  - `s "bass"` gives the instrument, and `clash` is counted once for the name
  - `# macro1 0.5 # pan 0 # room 1 # delay 0.25` gives those four mods and no others
  - `# cutoff 800` on a synth, and `# macro1 1` on a sample, still play and count `ignored` with the control's name
  - `syn9` with 8 slots, and `syn5` when empty, are unknown names
  - a name bound to slot 3 keeps mapping to slot 3 after `synthName(3)` changes
  - `ccn`, `ccv`, `midichan`, `midibend`, `progNum`, `miditouch` fail `trackerCheck` with `isn't available: tracker-live has no MIDI output`
  - all 16 slots accept `s "kick" # cutoff 800`
  - `patchToken("Lead v1.5")` is `lead_v1.5`; `patchToken("ost-pad.patch")` is `ost-pad`
- [ ] **Step 2:** Run `make test-engine`. Expected: compile failure.
- [ ] **Step 3: Implement.** `kSampleSlots` becomes 16 and the MIDI branch of `map()` goes. Order for a name: the bindings, then `synN`, then instruments, then synth names. Synth note = 60 + round(`note` + `n`), length as the old MIDI branch. Synth `vel` is 0..127 as it was for MIDI. Replace the vendored tests that check the MIDI split and list each one in `UPSTREAM.md`.
- [ ] **Step 4:** Run `make test-engine`. Expected: 0 failed.
- [ ] **Step 5: Commit** `feat(engine): synths and macros in every pattern`

---

### Task 8: Voice allocation

**Files:** Create `engine/live/voices.{h,cpp}`. Test: `engine/tests/test_voices.cpp`.

**Interfaces:**
- Consumes: `tc::Voice`, `Entry`, `EntryKind::Synth`.
- Produces:

```cpp
struct NoteStart { int slot; bool synth; int target; uint32_t id; const Entry* e; };  // target: track or synth slot
class VoiceSink { public:
    virtual void start(const NoteStart& n) = 0;
    virtual void stop(bool synth, int target, uint32_t id) = 0;
    virtual void dropped(int slot, char reason) = 0;      // 't' track taken, 'v' synth voices, 'l' load
};
class VoicePool : public Voice { public:
    static constexpr int kMaxTracks = 16, kMaxSynths = 16, kMaxPerTarget = 8;
    void init(int tracks, int synths, VoiceSink* sink);
    void setSynthVoices(int synth, int voices);           // stops the oldest above the new count
    void setSynthBudget(int notes);                       // the device's load limit; 0 = none
    void silenceSynth(int synth);
    int sounding(int synth) const;
};
```

- [ ] **Step 1: Write the failing tests:**
  - 3 tracks; patterns 0, 1, 2 each hold a note, and pattern 3 plays: the track with the oldest note is taken, `dropped(…, 't')` once
  - a pattern returns to its previous track when that is free
  - sample notes on one track obey `Entry::voices` (1 to 3): `voices 2` stops the oldest on the third note
  - synth 0 with 4 voices, 5 notes: the first is stopped, `'v'` reported, synth 1's note still sounds
  - budget 5; synth 0 holds one bass note (the oldest of all), synth 1 holds 4, and synth 1 starts another: synth 1's oldest stops with `'l'`, the bass still sounds
  - a late `noteOff` for a stolen note does nothing to the note that replaced it
  - `allOff` stops everything; every `start` has exactly one `stop` over 10,000 random calls (seeded)
- [ ] **Step 2:** Run `make test-engine`. Expected: compile failure.
- [ ] **Step 3: Implement** with fixed arrays. Use the `uint16_t` tag returned by `noteOn` to tell a stale `noteOff`.
- [ ] **Step 4:** Run `make test-engine`. Expected: 0 failed.
- [ ] **Step 5: Commit** `feat: voice allocation for samples and synths`

---

### Task 9: Runtime

**Files:** Create `engine/live/runtime.{h,cpp}`. Test: `engine/tests/test_runtime.cpp`.

**Interfaces:**
- Consumes: Tasks 5 to 8.
- Produces:

```cpp
struct SynthState { bool loaded; char engine[24], patch[64], name[16]; int voices; };
class LiveHost : public TrackerHost { public:
    virtual int patchCount() const = 0;
    virtual bool patch(int i, const char*& engine, const char*& patch, int& maxVoices) const = 0;
    virtual const SynthState& synth(int slot) const = 0;
    virtual void startLoad(int slot, int patch, int voices) = 0;   // returns at once; calls Runtime::loadDone later
};
struct EvalResult { bool ok; int slot; uint32_t hash; float cps; const char* code; SrcRange pos; char msg[96]; };
struct SlotStatus { enum S : uint8_t { Stopped, Queued, Playing } state; uint32_t hash, next; bool muted;
                    char err[96]; SrcRange errPos; };
class RuntimeEvents { public:
    virtual void slotChanged(int slot, const SlotStatus&) = 0;
    virtual void synthChanged(int slot, bool ok, const char* err) = 0;
    virtual void warn(const char* code, int slot, const char* msg) = 0;
    virtual void lit(int slot, uint32_t hash, SrcRange r, uint32_t atMs, uint32_t durMs) = 0;
};
class Runtime { public:
    void init(LiveHost*, VoiceSink*, RuntimeEvents*, int tracks);
    EvalResult eval(const char* text, int len);            // exactly one statement
    void silence(int slot); void mute(int slot, bool on); void unmuteAll(); void hush();
    const char* loadSynth(int slot, int voices, const char* name, int len);   // nullptr = started, else why not
    void loadDone(int slot, bool ok, const char* err);
    void instrumentsChanged(); void setLit(bool on);
    SlotStatus status(int slot) const; float cps() const; uint32_t nowMs() const;
    void tick(); void update();                             // audio block; main loop
};
```

Slots are 0-based here and 1-based on the wire.

- [ ] **Step 1: Write the failing tests.** Same host as Task 7 plus patches `FAT/Glass Pad` (max 8), `VAP/Glass Pad` (max 2), `ACD/Acid`.
  - `eval` of a good block: ok, `hash` equals FNV-1a of the body; status goes `Queued` (`next` set) then `Playing` (`hash` set, `next` 0) at the next cycle, with one `slotChanged` each
  - codes: `d1 $ s "a` gives `syntax`; `d1 $ fast "x" $ s "kick"` gives `check`; the mistyped chord gives `play`; each with `0 <= start < end <= len`
  - after each of those the old pattern's notes continue unbroken
  - two statements, an empty body, `hush`, and `d17 $ s "a"` are errors; `setcps 0.5` returns `cps == 0.5`
  - a late failure (Task 6's pattern) ends with `slotChanged` carrying the error and the **old** hash as playing
  - `loadSynth(3, 0, "glass_pad")` is refused because two engines have it, naming both; `"fat/glass_pad"` loads with 4 voices; `"vap/glass_pad"` gets 2; asking for 3 there is refused
  - during a load only that synth is silent; afterwards the running pattern sounds on the new patch
  - a failed load leaves the previous patch loaded and reports why
  - lit events carry the right hash and ranges **across a switch**: for 300 ms either side, steps of the old version name the old hash
  - 100 evaluations of one slot within one cycle: the last is playing afterwards
- [ ] **Step 2:** Run `make test-engine`. Expected: compile failure.
- [ ] **Step 3: Implement.** `eval` order: one block by `splitBlocks`, `parseFile`, `checkProgram`, `trackerCheck`, `trial`, bindings, `evaluate`. Each slot keeps 8 versions (hash, live-node ranges, bindings). Pick the oldest one for which `usesVersion` is false and whose last note was queued over 500 ms ago; if there is none, reuse the oldest unused. Convert `setcps` as `tidal_player.cpp:149-215` does. Nodes without a range report their nearest ancestor's.
- [ ] **Step 4:** Run `make test-engine`. Expected: 0 failed.
- [ ] **Step 5: Commit** `feat: live runtime`

---

### Task 10: Protocol server and `tracker-sim`

**Files:** Create `engine/live/server.{h,cpp}`, `sim/main.cpp`, `sim/project.{h,cpp}`, `sim/pty.{h,cpp}`, `sim/default.project`. Modify `Makefile` (`make sim` builds `build/tracker-sim`). Test: `engine/tests/test_server.cpp`, `tests/test_sim.py`.

**Interfaces:**
- Consumes: `Runtime`, `docs/protocol.md`.
- Produces: `class Server : public RuntimeEvents { void init(Runtime*, LiveHost*, const DeviceInfo&); void receive(const uint8_t*, int, uint32_t nowMs); int send(uint8_t* out, int cap); void poll(uint32_t nowMs); }` with two fixed queues: replies (never dropped) and events (`lit` dropped first).
- Command line:

```
tracker-sim [--project FILE] [--link PATH] [--notes FILE|-]
            [--reply-delay MS] [--drop-after SECONDS] [--load-time MS] [--fail-load NAME] [--noise] [--proto N]
```

It prints `port <path>` on stdout once ready. `--link` makes a symlink to the virtual port, replacing a stale one, so a restart keeps the same path. `--notes` lines: `<ms> d<N> sample|synth <target> <name> note=<n> vel=<v> dur=<ms> [mod=value ...]`.

Project file, one item per line, `#` comments: `tracks 8`, `synthslots 8`, `budget 24`, `instrument oneshot "BD 01.wav"`, `instrument slice 8 "amen break.wav"`, `patch FAT 8 "Glass Pad"`, `load 1 "fat/glass_pad" 4`. The default has 12 instruments covering every kind, 10 patches over 4 made-up engines (one duplicate name), and synths 1 to 3 loaded.

- [ ] **Step 1: Write the failing server tests** (C++, bytes in, bytes out):
  - each command in `docs/protocol.md` gives the documented reply
  - a request split into single bytes, and three requests in one write, both work
  - `eval 99999`, `eval x` and a body that stops for 1 s each give one `err`; input is then ignored until 250 ms of quiet, and the next `hello` works
  - an unknown command gives `err code=unknown`; a 2000-byte line gives `toolong`
  - with the output blocked and 5000 lit steps produced, all replies still arrive in order; at most 20 `lit` lines per second are sent, none over 1024 bytes
  - names with `"`, `\` and UTF-8 come back escaped
  - 1 MB of random bytes (seeded) never crashes and never stops a playing pattern
- [ ] **Step 2: Write the failing simulator tests** (Python, raw pyserial):
  - `eval` of `d1 $ s "bd_01*4"` puts 4 notes per cycle in the note log, spaced 1000 / 0.575 / 4 ms apart, within 10 ms
  - `lit` steps for them arrive within 100 ms of the note log's times
  - `eval` round trip: the median of 50 is under 20 ms and the worst is under 50 ms
  - closing and reopening the port leaves the pattern playing, and `status` shows its hash
- [ ] **Step 3:** Run both. Expected: FAIL.
- [ ] **Step 4: Implement.** The simulator is one loop: poll the port for up to 1 ms, run the audio blocks that are due by the steady clock, `update()`, flush. If it is more than 1 s behind (the Mac slept), skip ahead instead of catching up. Put the port in raw mode.
- [ ] **Step 5:** Run `make test-engine`, then `uv run pytest tests/test_sim.py`. Expected: PASS.
- [ ] **Step 6: Commit** `feat: simulated Tracker`

---

### Task 11: Link

**Files:** Create `src/tracker_live/link.py`, `src/tracker_live/simproc.py`. Test: `tests/test_link.py`.

**Interfaces:**
- Consumes: `protocol.py`, `tracker-sim`.
- Produces:

```python
LinkState = Literal["searching", "connected", "version_mismatch"]
@dataclass(frozen=True)
class Reply: ok: bool; fields: dict[str, str]; items: list[dict[str, str]]
class LinkDown(Exception): ...
class RequestTimeout(Exception): ...
class Link:
    def __init__(self, find_port: Callable[[], str | None],
                 on_event: Callable[[Message], None],
                 on_state: Callable[[LinkState, dict[str, str]], None]) -> None   # dict: hello's fields
    async def start(self) -> None
    async def stop(self) -> None
    async def request(self, command: str, *args: object, body: bytes | None = None, timeout: float = 2.0) -> Reply
def find_tracker() -> str | None       # by USB ID 16D0:1118 / 16D0:1119, /dev/cu.* only
class SimProcess:                      # async context manager; restarts the simulator if it dies
    def __init__(self, *args: str) -> None
    port: str
```

- [ ] **Step 1: Write the failing tests** against the real simulator:
  - connects, and `on_state` gets `("connected", fields)` with `fields["synths"] == "8"`
  - 20 requests at once each get their own reply
  - `--noise`: requests still work; `--reply-delay 3000`: `RequestTimeout` after 2 s, and the late reply isn't given to a later request
  - killing the simulator: pending requests raise `LinkDown` within 1 s, the state becomes `searching`, and restarting it on the same `--link` reconnects within 2 s
  - `--proto 2`: `version_mismatch`, and `request` raises `LinkDown`
  - `find_tracker` with faked `comports()` ignores other devices and never opens them
- [ ] **Step 2:** Run `uv run pytest tests/test_link.py`. Expected: FAIL, no module.
- [ ] **Step 3: Implement.** One daemon reader thread per open port hands lines to the event loop with `call_soon_threadsafe`. Writes go through `asyncio.to_thread` under a lock. Open the port exclusively. `hello` is sent on opening, before `connected` is reported.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: serial link with reconnecting`

---

### Task 12: Session and completion

**Files:** Create `src/tracker_live/session.py`, `src/tracker_live/complete.py`. Test: `tests/test_session.py`, `tests/test_complete.py` (a fake `request`, no port).

**Interfaces:**
- Consumes: `Block`, `SynthLine`, `Message`, `Reply`.
- Produces:

```python
Marker = Literal["playing", "queued", "edited", "muted", "error"]
@dataclass
class Slot: state: str; hash: int; next: int; muted: bool; error: str
@dataclass(frozen=True)
class Outcome: ok: bool; message: str; span: tuple[int, int] | None = None   # chars within block.body
@dataclass
class Library: instruments: list[dict]; synths: list[dict]; patches: list[dict]; functions: list[dict]
class Session:
    def __init__(self, request: Callable[..., Awaitable[Reply]], on_change: Callable[[], None]) -> None
    slots: dict[int, Slot]; library: Library; limits: dict[str, int]; cps: float | None; notice: str
    async def sync(self) -> None                       # lists and status, after connecting
    def disconnected(self) -> None
    def on_event(self, m: Message) -> None
    async def eval_block(self, b: Block) -> Outcome    # pattern, setcps, hush or synth; never raises
    async def eval_all(self, blocks: list[Block]) -> list[tuple[Block, Outcome]]
    async def hush(self) -> Outcome
    async def toggle_mute(self, slot: int) -> Outcome
    def marker(self, b: Block, blocks: list[Block]) -> Marker | None
    def lit_spans(self, m: Message, blocks: list[Block]) -> list[tuple[int, int, int]]   # start, end, ms to stay lit

@dataclass(frozen=True)
class Context: kind: Literal["sound", "patch", "function"]; prefix: str; start: int
@dataclass(frozen=True)
class Candidate: text: str; detail: str
def context_at(text: str, offset: int) -> Context | None
def candidates(ctx: Context, lib: Library, limit: int = 50) -> list[Candidate]
```

- [ ] **Step 1: Write the failing tests.** Session:
  - `pos=12:16` in a body with an emoji before it gives the right character span
  - markers: matching `hash` is `playing`; matching `next` is `queued`; another hash for that slot is `edited`; `muted` and `error` win over those. With two `d1` blocks, only the one whose hash matches has a marker; if neither matches, the last one shows `edited`
  - `eval_all` sends, in order: `eval` of setcps; `synth` only for lines whose patch or voice count differs from `library.synths`; the patterns, **only after** every `synth` event has arrived. A failed load is reported and the patterns still go
  - a `synth` event that never comes: `eval_all` goes on after 10 s with an error for that load
  - `eval_block` on a `synth` block always sends it, and its outcome waits for the `synth` event
  - after `LinkDown`: `Outcome(False, "Not connected to a Tracker")`. After `RequestTimeout`: `status` is requested once and the evaluation isn't repeated
  - `lit` steps for a hash that is in no current block are ignored
  - a `library` event fetches the lists again
- [ ] **Step 2: Write the failing completion tests:**

```python
@pytest.mark.parametrize("text,kind,prefix", [          # | is the cursor
    ('d1 $ s "ki|"', "sound", "ki"), ('d1 $ sound "<kick gl|', "sound", "gl"),
    ('d1 $ s "kick*4 [~ sn|]"', "sound", "sn"), ('synth 4 "gla|"', "patch", "gla"),
    ('d1 $ fa|', "function", "fa"), ('d1 $ s "a" # ga|', "function", "ga")])
def test_context(text, kind, prefix): ...

@pytest.mark.parametrize("text", ['d1 $ n "0 c|"', '-- fa|', 'd1 $ s "kick*|"', 'd|', 'd1 $ fast 2|'])
def test_no_completion_here(text): ...

def test_sound_candidates():
    # instruments, then loaded synths by name, then syn1.. for loaded slots; prefix matches before
    # matches elsewhere in the word; details read "instrument", "synth 4 · FAT"

def test_ambiguous_patch_is_offered_with_its_engine():
    # patches FAT/glass_pad and VAP/glass_pad -> "fat/glass_pad", "vap/glass_pad"
```

- [ ] **Step 3:** Run both files. Expected: FAIL, no modules.
- [ ] **Step 4: Implement both.**
- [ ] **Step 5:** Run the tests. Expected: PASS.
- [ ] **Step 6: Commit** `feat: session state and completion`

---

### Task 13: The app: evaluate, errors, mute, hush, markers

**Files:** Create `src/tracker_live/ui/app.py`, `src/tracker_live/cli.py`; add the `tracker-live` script to `pyproject.toml`. Test: `tests/test_app.py`.

**Interfaces:**
- Consumes: `CodeArea`, `Link`, `Session`, `split_blocks`, `SimProcess`.
- Produces: `class TrackerLiveApp(App)` with `__init__(self, path: Path | None, find_port: Callable[[], str | None], state_dir: Path)`; `status_text: str` (the message line), `header_text: str`. `cli.main(argv: list[str] | None = None) -> int` with the three forms in the spec.

Layout as in the spec: header (name, `*` if unsaved, connection, tempo), code, message line, key line with exactly ` ^E Eval  ^A All  ^T Mute  ^K Hush  ^O Save  ^X Exit  ^G Help`. Header connection text: `● <device>`, `○ Looking for a Tracker…`, or `○ Tracker speaks protocol N, this editor speaks 1`.

- [ ] **Step 1: Write the failing tests** (Textual pilot with the real simulator and its note log):
  - type a block, press `^E`: the marker goes `queued` then `playing`, notes appear in the log, the message is `d1 ok`
  - break the block and press `^E`: cursor on the error, message shown, marker `error`, old notes continue. Fix it and press `^E`: the error mark is gone
  - **text changed in flight** (`--reply-delay 300`): `^E` on a bad block, then at once insert two lines above it: the error mark covers the same word, and the cursor doesn't move if it is in another block. If the bad block itself was edited, only the message is shown
  - **mashing:** 10 times, change a number and press `^E` without waiting: at the end the last number is playing and the marker is `playing`
  - `^T` toggles `muted`; `^K` stops every note within 100 ms and clears the markers
  - `^E` on a blank line evaluates the block above; in an empty document the message is `Nothing to evaluate here`
  - with no Tracker the app opens, typing works, and `^E` says `Not connected to a Tracker`
- [ ] **Step 2:** Run `uv run pytest tests/test_app.py`. Expected: FAIL, no module.
- [ ] **Step 3: Implement.** Evaluations run in an `exclusive=False` worker group, one at a time per slot; while one is in flight, only the newest waiting text for that slot is kept. Track an evaluated block through edits by re-splitting and matching its body, so a moved block is still found. Mute and hush don't wait behind evaluations.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Run `uv run tracker-live --sim` in a real terminal and evaluate a block by hand.
- [ ] **Step 6: Commit** `feat: evaluate blocks from the editor`

---

### Task 14: Lit steps, synth loading and evaluate all

**Files:** Modify `src/tracker_live/ui/app.py`. Test: `tests/test_app_live.py`.

**Interfaces:** Consumes `Session.lit_spans`, `Session.eval_all`, `CodeArea.set_lit`. Produces nothing new.

- [ ] **Step 1: Write the failing tests:**
  - `s "bd_01 sn_01"`: each word is lit in turn, and the sampled lit times are within 100 ms of the note log
  - editing the block turns its lighting off; evaluating turns it back on; a line inserted above moves the lighting with the block
  - `synth 4 "acid"` with `^E` shows `synth 4: loading…`, then `synth 4: acid, 4 voices`
  - `^A` on a set with tempo, two synths and three patterns: everything plays; pressing it again sends no `synth` requests
  - `--fail-load acid`: the message names it and the patterns still start
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** Redraw lighting from one 30 Hz timer, not per message, and keep a step lit for its duration with a minimum of 80 ms.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: lit steps, synth loading, evaluate all`

---

### Task 15: Files, recovery, clipboard, find, help, exit

**Files:** Create `src/tracker_live/ui/screens.py`. Modify `ui/app.py`. Test: `tests/test_files.py`.

**Interfaces:** Produces modal screens `PromptScreen(label, initial) -> str | None`, `ChoiceScreen(question, choices: list[tuple[str, str]]) -> str | None` (key letter, label), `HelpScreen`.

- [ ] **Step 1: Write the failing tests:**
  - `^O` on a new file asks for a name; on a named one it saves; the file gets exactly the text, with a newline at the end
  - saving keeps the file's permissions, and follows a symlink instead of replacing it
  - CRLF files load, and save back as CRLF; a file that isn't UTF-8 isn't opened, and the message says so and leaves the file alone
  - a read-only file: the message gives the reason, the text stays, the file is unchanged, and `^O` offers another name
  - the file changed on disk since it was opened: saving asks first
  - **recovery:** edit, wait 2 s, kill the process without exiting; the next start offers the text; declining deletes it; a normal save removes it
  - `^X`: clean and silent exits at once; unsaved asks `Save changes? Yes / No / Cancel`; playing asks `Stop the music? Yes / No / Cancel`; `No` leaves notes running in the log; disconnected skips that question
  - `^F` finds, wraps, ignores case, and Enter goes to the next match
  - copy then paste works, including text with emoji
  - `^G` lists every key in the spec's table
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** Recovery files live in `~/.local/state/tracker-live/recovery/`, named by a hash of the document's path, written at most every 1 s. Copy uses `pbcopy` and paste uses `pbpaste` when present, else Textual's clipboard, because Terminal.app doesn't support the escape code Textual uses.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: files, recovery, find, help and exit`

---

### Task 16: Completion popup and library browser

**Files:** Create `src/tracker_live/ui/popup.py`. Modify `ui/app.py`, `ui/code_area.py`. Test: `tests/test_popup.py`.

**Interfaces:** Consumes `context_at`, `candidates`. Produces `CompletionPopup` (an overlay that never takes focus) and `BrowserScreen(library) -> str | None`.

- [ ] **Step 1: Write the failing tests:**
  - typing `d1 $ s "bd` shows the popup under the cursor with `bd_01` first; `Tab` completes it; `Escape` closes it until the next word
  - `Up` / `Down` move in the open popup and in the text otherwise; `Enter` always inserts a new line
  - `Tab` with no popup inserts two spaces
  - near the bottom or right edge the popup stays on screen
  - the popup closes when the cursor leaves the word, and never opens from pasting
  - with a 2000-item library, the time from key press to updated text is under 30 ms
  - `^P` lists instruments and patches, filters as you type, and Enter inserts the name at the cursor; on a `synth` line it offers patches only
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: autocomplete and library browser`

---

### Task 17: Whole-system check and README

**Files:** Create `README.md`, `tests/test_done.py`. Modify anything these turn up.

- [ ] **Step 1: Write `test_done.py`**, one test for each of the spec's seven "Done means" items, driving the app against the simulator. For item 6, start `tracker-sim --link PATH` separately, kill it, edit, restart it: the text is intact, the header shows connected, slots show as stopped, nothing was re-evaluated, and `^A` brings the set back.
- [ ] **Step 2:** Run `make test-engine && uv run pytest`. Expected: all PASS. Run the Python tests three times to catch timing-dependent ones.
- [ ] **Step 3: Soak test** (`tests/soak.py`, not part of the normal run): 10 minutes of random edits, evaluations, loads, mutes and disconnections. Expected: no crash, no slot silent without a reason in the log, simulator and editor memory stable.
- [ ] **Step 4: Check by hand** in Terminal.app, plus iTerm2 and Ghostty if installed: every key in the spec's table, `⌘V` paste, resizing, light and dark themes. Record the results in the README.
- [ ] **Step 5: Write the README:** what it is, that it works only with the simulator until the firmware exists, how to install and start it, the keys, the `synth` line, and the licence with credit to Tracker Cycles and TidalCycles.
- [ ] **Step 6: Commit** `docs: README and end-to-end checks`
