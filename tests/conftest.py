# SPDX-License-Identifier: GPL-3.0-or-later
import logging
import subprocess
from functools import partial
from pathlib import Path

import pytest
from desk import at_the_simulator

from tracker_live.faults import LOGGER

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


@pytest.fixture(autouse=True)
def no_faults(request):
    """What the editor survives fails the test: an error that the package logs, here or in a program it starts.

    A test that causes some on purpose has the mark `faults`.
    """
    folder = request.getfixturevalue("tmp_path") if "tmp_path" in request.fixturenames else None
    errors = []
    handler = logging.Handler(logging.ERROR)
    handler.emit = lambda record: errors.append(logging.Formatter().format(record))
    logger = logging.getLogger(LOGGER)
    logger.addHandler(handler)
    yield
    logger.removeHandler(handler)
    if not request.node.get_closest_marker("faults"):
        if folder:
            errors += [f.read_text() for f in folder.rglob("errors.log")]
        assert not errors, "\n".join(errors)


@pytest.fixture
def desk(built, tmp_path):
    """`async with desk(*simulator_options, text=...) as d`: the app, connected to a simulator of its own."""
    built("tracker-sim")
    return partial(at_the_simulator, tmp_path)
