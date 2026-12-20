#!/bin/bash
# Builds the firmware with my-settings.h. Copies nothing to the card.
cd "$(dirname "$0")" || exit 1
if [ ! -d toolchain ]; then echo "Run ./setup.sh first."; exit 1; fi
T="$(pwd)/toolchain/gcc-arm-none-eabi-10.3-2021.10/bin/arm-none-eabi-"
LOG=build.log
echo "Building (full log: build.log)..."
if ! make plus NPROC="$(getconf _NPROCESSORS_ONLN)" TOOLCHAIN="$T" > "$LOG" 2>&1; then
    echo "BUILD FAILED. Don't use the .ptf file in build/: it's from an earlier build."
    grep -hE "error:|undefined reference|overflowed" "$LOG" | sort -u | head -10
    exit 1
fi
python3 -I tools/mem_budget.py platforms/imx/build-PLUS/TrackerPlus.axf > memory.log 2>&1
if [ $? -ne 0 ] || grep -q "LOW" memory.log; then
    echo "BUILT, BUT MEMORY IS TOO TIGHT. Don't flash this one."
    cat memory.log
    exit 1
fi
PTF="$(sed -n 's/^-> Output: //p' "$LOG" | tail -1)"
if [ ! -f "$PTF" ]; then
    echo "BUILT, but I can't find the .ptf file. See build.log"
    exit 1
fi
echo "Done: $PTF"
echo "To install, copy it to the card's /Firmware folder and flash it on the Tracker."
