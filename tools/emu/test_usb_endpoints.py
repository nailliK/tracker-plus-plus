# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The USB endpoint numbers keep clear of NXP's erratum ERR050101.

The RT1050 has a fault without a fix in the chip: when the computer polls an IN endpoint of another
device on the same hub, and one of our isochronous IN endpoints has that number, any of our OUT
endpoints can stop answering. The driver still sees it as ready. On the unit, Live mode's serial port
went deaf seconds after the editor connected, with USB audio on at High-Speed. NXP's way round it is a number that
no other device uses: 1 to 4 are in most keyboards, mice, hubs and audio interfaces, 6 in webcams.

The firmware's own USB_DeviceGetConfigurationDescriptor runs here, for each set of interfaces, and the endpoints are read from what it would send to the computer.
This can't show that the port works on the unit: the emulator has no USB controller.

Usage: python tools/emu/test_usb_endpoints.py build/emu/TrackerPlus_MT_full.axf
"""
from __future__ import annotations

import sys
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from machine import Machine  # noqa: E402

TAKEN = {1, 2, 3, 4, 6}  # IN endpoint numbers that other devices often have
ISO, IN = 1, 0x80
failures = 0


def check(cond: bool, name: str, detail: str = "") -> None:
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures += 1


def endpoints(m: Machine, state: tuple[int, ...]) -> list[tuple[int, int]]:
    """(address, transfer type) of each endpoint in the configuration descriptor."""
    midi, audio_in, audio_out, storage, serial = state
    channels = m.read(m.addr("g_UsbState") + 7, 1)
    m.write(m.addr("g_UsbState"), bytes((midi, audio_in, audio_out, storage, serial, 0, 0)) + channels)
    ask = m.alloc(12)
    m.write(ask, bytes(12))  # buffer, length, configuration 0
    if m.call(m.addr("USB_DeviceGetConfigurationDescriptor"), 0, ask) != 0:
        raise SystemExit("FAIL the firmware gave no configuration descriptor")
    data = m.read(m.r32(ask), m.r32(ask + 4))
    found, i = [], 0
    while i < len(data):
        if data[i] < 2:
            raise SystemExit(f"FAIL a descriptor of length {data[i]} at {i}")
        if data[i + 1] == 5:
            found.append((data[i + 2], data[i + 3] & 3))
        i += data[i]
    if i != len(data):
        raise SystemExit("FAIL the last descriptor is cut off")
    return found


def main() -> int:
    m = Machine(Path(sys.argv[1]))
    seen_iso = 0
    for state in product((0, 1), repeat=5):
        if not any(state):
            continue
        name = " ".join(
            n for n, on in zip(("midi", "28-out", "2-in", "storage", "serial"), state) if on)
        found = endpoints(m, state)
        addresses = [a for a, _ in found]
        iso_in = [a & 15 for a, kind in found if kind == ISO and a & IN]
        iso_out = [a & 15 for a, kind in found if kind == ISO and not a & IN]
        seen_iso += len(iso_in)
        check(len(set(addresses)) == len(addresses), f"{name}: no endpoint twice", str([hex(a) for a in addresses]))
        check(all(0 < a & 15 < 8 for a in addresses), f"{name}: the controller has them all", str(addresses))
        check(not TAKEN & set(iso_in), f"{name}: audio's IN endpoints have numbers that others don't use", str(iso_in))
        check(set(iso_out) <= set(iso_in), f"{name}: the feedback endpoint has its stream's number",
              f"out {iso_out}, in {iso_in}")
    check(seen_iso > 0, "isochronous IN endpoints were there to check")
    print(f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
