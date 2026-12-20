from pathlib import Path

import pytest
import yaml

from agentic_auctions.config import SCALE, load_experiment

THEORY = Path(__file__).parents[1] / "experiments" / "theory.yaml"


def test_amounts_are_exact(tmp_path):
    config = tmp_path / "experiment.yaml"
    config.write_text(THEORY.read_text().replace("high: 1", "high: 9007199254.000001"))
    assert load_experiment(config).uniform.high == 9007199254 * SCALE + 1


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("high: 1", "high: 0.10000000000000001"),
        ("high: 1", "high: 0"),
        ("100", "0"),
        ("100", "true"),
        ("[42]", "[42, 42]"),
        ("[42]", "[]"),
        ("alice", "bob"),
        ("first_price", "english"),
        ("winner_and_price", "hidden"),
        ("reserve: 0", "reserve: 0.01"),
        ("random", "unknown"),
        ("reserve: 0", "unknown: 0"),
        ("reserve: 0", "reserve: 0\nreserve: 1"),
        ("reserve: 0", "reserve: !!python/tuple [1]"),
    ],
)
def test_invalid_yaml(tmp_path, before, after):
    config = tmp_path / "experiment.yaml"
    config.write_text(THEORY.read_text().replace(before, after))
    with pytest.raises((ValueError, yaml.YAMLError)):
        load_experiment(config)
