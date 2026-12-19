# SPDX-License-Identifier: GPL-3.0-or-later
import subprocess
from pathlib import Path

import pytest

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
