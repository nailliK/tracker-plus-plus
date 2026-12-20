# SPDX-License-Identifier: GPL-3.0-or-later
import inspect
import logging
import os
import re
import shutil
import subprocess
import tempfile
from functools import partial
from pathlib import Path

import pytest

# Before anything of ours is imported: no test, and no program that one starts, can reach the user's own
# files or clipboard.
_AWAY = Path(tempfile.mkdtemp(prefix="tracker-live-tests-"))
_REAL_PATH = os.environ["PATH"]
for _name, _does in {"pbcopy": 'cat > "$FAKE_CLIPBOARD"', "pbpaste": 'cat "$FAKE_CLIPBOARD" 2>/dev/null; true'}.items():
    (_AWAY / "bin").mkdir(exist_ok=True)
    (_AWAY / "bin" / _name).write_text(f"#!/bin/sh\n{_does}\n")
    (_AWAY / "bin" / _name).chmod(0o755)
(_AWAY / "home").mkdir()
os.environ.update(
    HOME=str(_AWAY / "home"), PATH=f"{_AWAY / 'bin'}:{_REAL_PATH}", FAKE_CLIPBOARD=str(_AWAY / "clipboard")
)

from desk import as_in_the_program, at_the_simulator  # noqa: E402

from tracker_live.faults import LOGGER  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


TARGETS = ("tracker-sim", "blocks", "token")
IN_A_WORKER = "PYTEST_XDIST_WORKER" in os.environ
SOME_SEEDS = 3


def pytest_addoption(parser):
    parser.addoption(
        "--all-seeds", action="store_true", help=f"the tests that do things at random: all seeds, not only {SOME_SEEDS}"
    )


def pytest_generate_tests(metafunc):
    if mark := metafunc.definition.get_closest_marker("seeds"):
        (count,) = mark.args
        metafunc.parametrize("seed", range(count if metafunc.config.getoption("all_seeds") else SOME_SEEDS))


def make(target):
    """Why it can't be built, or ""."""
    r = subprocess.run(["make", target], cwd=ROOT, capture_output=True, text=True)
    return f"make {target} failed:\n{r.stdout}{r.stderr}" if r.returncode else ""


def pytest_configure(config):
    """With several workers: build everything before they start, as they would all do it at once in one folder."""
    if IN_A_WORKER or not getattr(config.option, "numprocesses", None):
        return
    for target in TARGETS:
        if problem := make(target):
            pytest.exit(problem, returncode=1)


def pytest_unconfigure():
    shutil.rmtree(_AWAY, ignore_errors=True)


@pytest.fixture(autouse=True)
def clipboard(tmp_path_factory, monkeypatch):
    """The file that the fake `pbcopy` and `pbpaste` use, a new one for each test."""
    file = tmp_path_factory.mktemp("clipboard") / "clipboard"
    monkeypatch.setenv("FAKE_CLIPBOARD", str(file))
    for name in ("pbcopy", "pbpaste"):
        assert shutil.which(name) == str(_AWAY / "bin" / name)
    return file


@pytest.fixture(scope="session")
def built():
    """built(target) runs `make target` once and returns build/<target>."""
    done = set(TARGETS) if IN_A_WORKER else set()

    def build(target: str) -> Path:
        if target not in done:
            if problem := make(target):
                pytest.fail(problem, pytrace=False)
            done.add(target)
        return ROOT / "build" / target

    return build


@pytest.fixture(autouse=True)
def no_faults(request):
    """What the editor survives fails the test: an error that the package logs, here or in a program it starts.

    A test that causes some on purpose has the mark `faults(text, ...)`: each error must contain one of the texts.
    """
    folder = request.getfixturevalue("tmp_path") if "tmp_path" in request.fixturenames else None
    errors = []
    handler = logging.Handler(logging.ERROR)
    handler.emit = lambda record: errors.append(logging.Formatter().format(record))
    logger = logging.getLogger(LOGGER)
    logger.addHandler(handler)
    yield
    logger.removeHandler(handler)
    if folder:
        for file in folder.rglob("errors.log"):
            errors += re.split(r"\n\n(?=\d{4}-\d\d-\d\d )", file.read_text())
    mark = request.node.get_closest_marker("faults")
    expected = mark.args if mark else ()
    assert expected or not mark, "the mark `faults` needs the text of the error"
    others = [error for error in errors if not any(text in error for text in expected)]
    assert not others, "\n".join(others)


@pytest.fixture
async def _eager_tasks():
    as_in_the_program()


@pytest.fixture(autouse=True)
def like_the_program(request):
    """Every async test runs its tasks as the program does."""
    if inspect.iscoroutinefunction(request.function):
        request.getfixturevalue("_eager_tasks")


@pytest.fixture
def desk(built, tmp_path):
    """`async with desk(*simulator_options, text=...) as d`: the app, connected to a simulator of its own."""
    built("tracker-sim")
    return partial(at_the_simulator, tmp_path)
