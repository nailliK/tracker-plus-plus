#!/bin/bash
# Gets the latest Polyend CE and MT+, merges them into our firmware, and builds and tests it.
# Also downloads the newest LarkOS synths, JHNY effects and WR2 to downloads/ (they can't be merged).
# If a merge, the build or a test fails, the code goes back to how it was. Copies nothing to the card.
#
#   ./update.sh          do it
#   ./update.sh --check  only say what's new
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"; TESTLOG="$ROOT/update-tests.log"
CHECK=0
case "$1" in "") ;; --check) CHECK=1 ;; *) sed -n '2,7p' "$0"; exit 2 ;; esac

if [ ! -d toolchain ] || [ ! -d venv ]; then echo "Run ./setup.sh first."; exit 1; fi

# ---- Sources we merge: name, address, branch ----
MERGE="
MT+|https://github.com/FatRodzianko/Modular-Trackular-Plus.git|modular
CE|https://github.com/polyend/tracker-ce.git|main
"
if [ $CHECK = 0 ]; then
    if [ -e "$ROOT/.git/MERGE_HEAD" ] || [ -n "$(git status --porcelain --untracked-files=no | grep -v ' my-settings.h$')" ]; then
        echo "STOPPED: there are changes that aren't committed (my-settings.h is fine):"
        git status --short --untracked-files=no; exit 1
    fi
fi

START="$(git rev-parse HEAD)"
BUILT=0
undo() {
    if [ $BUILT = 1 ]; then  # don't leave a rejected firmware where it could be flashed
        for f in "$ROOT"/build/TrackerPlus_*.ptf; do [ -e "$f" ] && mv "$f" "$f.rejected"; done
        echo "The firmware from this try is marked .rejected. Run build.sh to build the old version again."
    fi
    git merge --abort 2>/dev/null
    if git reset -q --keep "$START"; then echo "The code is back to how it was ($(git rev-parse --short HEAD))."
    else echo "COULDN'T PUT THE CODE BACK. It was at $START."; fi
    exit 1
}
trap 'echo; echo "Interrupted."; undo' INT TERM

echo "== CE and MT+"
NEW=0
while IFS='|' read -r name url branch; do
    [ -z "$name" ] && continue
    ref="refs/remotes/update/$(echo "$name" | tr -d '+')"
    if ! git fetch -q --no-tags "$url" "+refs/heads/$branch:$ref" < /dev/null; then
        echo "$name: COULDN'T DOWNLOAD IT."; undo
    fi
    n="$(git rev-list --count "HEAD..$ref")"
    if [ "$n" = 0 ]; then echo "$name: nothing new"; continue; fi
    NEW=1
    echo "$name: $n new commits, up to $(git log -1 --format='%h, %ad' --date=short "$ref")"
    git log --no-merges --format='    %s' -8 "HEAD..$ref" | cut -c1-110
    [ $CHECK = 1 ] && continue
    if ! git merge -q --no-edit -m "Merge the latest $name" "$ref" > "$ROOT/update-merge.log" 2>&1 < /dev/null; then
        # README.md is ours, not MT+'s: when it's the only clash, keep ours
        if [ "$(git diff --name-only --diff-filter=U)" = "README.md" ] && git checkout -q --ours README.md &&
            git add README.md && git commit -q --no-edit; then
            continue
        fi
        echo "$name CHANGED THE SAME CODE WE DID, so it needs merging by hand:"
        git diff --name-only --diff-filter=U | sed 's/^/    /'
        grep -E "^(error|fatal)" "$ROOT/update-merge.log"
        undo
    fi
done <<< "$MERGE"

echo; echo "== Synths, effects and WR2 (downloaded, not merged)"
if [ $CHECK = 1 ]; then python3 -I "$ROOT/scripts/get_extras.py" --check; else python3 -I "$ROOT/scripts/get_extras.py"; fi < /dev/null

echo
[ $CHECK = 1 ] && exit 0
if [ $NEW = 0 ]; then echo "CE and MT+ are already up to date. Nothing to build."; exit 0; fi

echo "== Build"
BUILT=1
"$ROOT/build.sh" || undo
echo; echo "== Tests (log: $TESTLOG)"
PY="$ROOT/venv/bin/python"; AXF="$ROOT/platforms/imx/build-PLUS/TrackerPlus.axf"
: > "$TESTLOG"
t() {
    local label="$1"; shift
    if (cd "$ROOT" && "$PY" "$ROOT/scripts/run_emu.py" "$@") >> "$TESTLOG" 2>&1 < /dev/null; then echo "ok    $label"
    else echo "FAIL  $label"; grep "^FAIL" "$TESTLOG" | head -5; undo; fi
}
t "starts up" tools/emu/test_static_init.py "$AXF"
if [ -d "$ROOT/test-project" ]; then
    if ! make -C "$ROOT" psyn TOOLCHAIN="$ROOT/toolchain/gcc-arm-none-eabi-10.3-2021.10/bin/arm-none-eabi-" >> "$TESTLOG" 2>&1 < /dev/null; then
        echo "FAIL  building the synths that the tests use"; undo
    fi
    t "12 synths" tools/emu/test_moresynths.py "$AXF" "$ROOT/test-project"
    t "weighted random slices" tools/emu/test_wr2.py "$AXF" "$ROOT/test-project"
else
    echo "skip  12 synths, weighted random slices (no test-project folder: see the README)"
fi

echo; echo "UPDATED. To go back to before: git reset --keep $(git rev-parse --short "$START")"
CARD="$(git diff --name-only "$START" HEAD -- sd-card)"
if [ -n "$CARD" ]; then
    echo "This update also has $(echo "$CARD" | wc -l | tr -d ' ') new or changed files for the card, in sd-card/. Check them before copying."
fi
