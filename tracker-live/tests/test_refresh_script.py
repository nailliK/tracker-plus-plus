# SPDX-License-Identifier: GPL-3.0-or-later
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "refresh-firmware-engine.sh"


def run(target, check=True):
    env = dict(os.environ, TL_REFRESH_ALLOW_DIRTY="1")
    return subprocess.run(["sh", str(SCRIPT), str(target)], capture_output=True, text=True, env=env, check=check)


def head(*fmt):
    return subprocess.run(["git", "log", "-1", *fmt, "--", "."], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def cpp_and_h(folder):
    return sorted(p.name for p in (ROOT / folder).iterdir() if p.suffix in (".h", ".cpp"))


def test_copies_engine_and_writes_source(tmp_path):
    (tmp_path / "core/mods").mkdir(parents=True)
    run(tmp_path)
    engine = tmp_path / "core/mods/live/engine"
    assert names(engine / "core") == cpp_and_h("engine/core")
    assert names(engine / "live") == cpp_and_h("engine/live")
    lines = (engine / "SOURCE").read_text().splitlines()
    assert lines == [
        f"tracker-live {head('--format=%H')}",
        f"date {head('--format=%cI')}",
        "refresh with scripts/refresh-firmware-engine.sh in tracker-live",
    ]
    for name in ("ADDITIONAL-PERMISSION", "LICENSE", "COPYING"):
        assert (engine / name).exists()


def test_refuses_without_core_mods(tmp_path):
    assert run(tmp_path, check=False).returncode != 0
    assert not (tmp_path / "core").exists()


def test_refuses_a_dirty_tree(tmp_path):
    (tmp_path / "core/mods").mkdir(parents=True)
    marker = ROOT / "zz-dirty-marker.tmp"
    marker.write_text("x")
    try:
        env = {k: v for k, v in os.environ.items() if k != "TL_REFRESH_ALLOW_DIRTY"}
        done = subprocess.run(["sh", str(SCRIPT), str(tmp_path)], capture_output=True, text=True, env=env)
    finally:
        marker.unlink()
    assert done.returncode != 0
    assert not (tmp_path / "core/mods/live").exists()


def test_removes_files_the_engine_no_longer_has(tmp_path):
    engine = tmp_path / "core/mods/live/engine"
    (engine / "core").mkdir(parents=True)
    (engine / "live").mkdir()
    (engine / "core/old.cpp").write_text("x")
    (engine / "live/old.h").write_text("x")
    (tmp_path / "core/mods/other.txt").write_text("keep")
    run(tmp_path)
    assert not (engine / "core/old.cpp").exists()
    assert not (engine / "live/old.h").exists()
    assert (tmp_path / "core/mods/other.txt").read_text() == "keep"
