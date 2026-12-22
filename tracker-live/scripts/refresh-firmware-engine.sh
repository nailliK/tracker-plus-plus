#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copy tracker-live's engine into the firmware: core/mods/live/engine/ of the repo it is in, or of TARGET.
# Usage: scripts/refresh-firmware-engine.sh [TARGET]
# Touches nothing else in the target and never commits there.
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)

[ $# -le 1 ] || { echo "usage: $0 [TARGET]" >&2; exit 2; }
target=${1:-$here/..}

[ -d "$target/core/mods" ] || { echo "$target has no core/mods/" >&2; exit 1; }

if [ "${TL_REFRESH_ALLOW_DIRTY:-}" != 1 ]; then
    if [ -n "$(git -C "$here" status --porcelain -- .)" ]; then
        echo "tracker-live has uncommitted changes; commit them first" >&2
        exit 1
    fi
fi

# tracker-live is a folder of the firmware repo: name the last commit that changed it, not the repo's head.
hash=$(git -C "$here" log -1 --format=%H -- .)
date=$(git -C "$here" log -1 --format=%cI -- .)

dest=$target/core/mods/live/engine
rm -rf "$dest/core" "$dest/live"
mkdir -p "$dest/core" "$dest/live"

for folder in core live; do
    for file in "$here/engine/$folder"/*.h "$here/engine/$folder"/*.cpp; do
        [ -f "$file" ] && cp "$file" "$dest/$folder/"
    done
done

cp "$here/engine/LICENSE" "$here/engine/COPYING" "$here/ADDITIONAL-PERMISSION" "$dest/"

{
    echo "tracker-live $hash"
    echo "date $date"
    echo "refresh with scripts/refresh-firmware-engine.sh in tracker-live"
} > "$dest/SOURCE"
