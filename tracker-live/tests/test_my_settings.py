# SPDX-License-Identifier: GPL-3.0-or-later
"""MY_SYNTH_n lines name an engine by its place in the Model list or by name."""

from my_settings import MODELS, _read

TEXT = """
#define MY_SYNTH_1  4, 1
#define MY_SYNTH_2  "ACD", 2
#define MY_SYNTH_3  99, 0
#define MY_TOTAL_VOICES 8
#define MY_VOICES_PER_SYNTH 8
"""


def test_the_models_are_the_simulators_engines_in_ces_order():
    assert MODELS == sorted(MODELS, key=str.lower) and len(set(MODELS)) == len(MODELS) and MODELS


def test_by_place_and_by_name():
    settings = _read(TEXT)
    first = MODELS[0]
    fourth = MODELS[3] if len(MODELS) > 3 else first  # a place past the list is the first
    assert settings.synths == [(fourth, 1), ("ACD", 2), (first, 0)]
    assert (settings.total_voices, settings.voices_per_synth) == (8, 8)
