# SPDX-License-Identifier: GPL-3.0-or-later
import subprocess
from functools import partial
from pathlib import Path

import pytest
from desk import at_the_simulator

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def built():
    """built(target) runs `make target` once and returns build/<target>."""
    done: dict[str, Path] = {}

    def build(target: str) -> Path:
        if target not in done:
            r = subprocess.run(["make", target], cwd=ROOT, capture_output=True, text=True)
            if r.returncode != 0:
                pytest.fail(f"make {target} failed:\n{r.stdout}{r.stderr}", pytrace=False)
            done[target] = ROOT / "build" / target
        return done[target]

    return build


@pytest.fixture
def desk(built, tmp_path):
    """`async with desk(*simulator_options, text=...) as d`: the app, connected to a simulator of its own."""
    built("tracker-sim")
    return partial(at_the_simulator, tmp_path)
