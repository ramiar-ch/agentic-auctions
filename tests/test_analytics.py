from math import sqrt
from statistics import fmean

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentic_auctions.agents import Action, Rationale
from agentic_auctions.analytics import best_profit, report
from agentic_auctions.config import SCALE, Bidder, Experiment
from agentic_auctions.exchange import RoundKey, RoundResult, clear
from agentic_auctions.replay import replay
from agentic_auctions.runner import run
from agentic_auctions.store import open_store

BIDDERS = tuple(Bidder(id=b, strategy="equilibrium") for b in ("a", "b", "c"))


@given(
    st.sampled_from(["first_price", "second_price"]),
    st.dictionaries(st.sampled_from(("a", "b", "c")), st.integers(0, 10)),
    st.permutations(("a", "b", "c")),
    st.integers(0, 10),
    st.integers(0, 10),
)
def test_best_response_matches_exhaustive_search(format, bids, order, reserve, value):
    key = RoundKey(seed=1, format=format, number=1)
    order = tuple(order)
    actual = clear(format, bids.items(), reserve, order)
    result = RoundResult(key, {"a": value}, bids, order, actual)
    possibilities = [0]
    for amount in range(12):
        alternative = clear(format, (bids | {"a": amount}).items(), reserve, order)
        if alternative.winner == "a":
            possibilities.append(value - alternative.price)
    assert best_profit(result, "a", reserve) == max(possibilities)


def test_multiple_seed_convergence_and_pairing(tmp_path):
    config = Experiment(seeds=tuple(range(8)), rounds=250, bidders=BIDDERS)
    with open_store(tmp_path / "simulation.sqlite") as store:
        projection = replay(store.read(run(config, store)))
    result = report(projection)
    # Uniform order statistics for n=3: Var(2/3 * max) = 1/60, Var(median) = 1/20.
    for format, variance in (("first_price", 1 / 60), ("second_price", 1 / 20)):
        summary = result.formats[format]
        tolerance = 5 * sqrt(variance / summary.rounds) + 2 / SCALE
        assert summary.benchmark == 0.5
        assert abs(summary.revenue.mean - 0.5) < tolerance
        assert summary.revenue.ci95[0] < summary.revenue.mean < summary.revenue.ci95[1]
        assert summary.treasury_delta + sum(summary.profit_by_bidder.values()) == pytest.approx(0)
    second = result.formats["second_price"]
    assert second.truthfulness.mean == 1.0 and second.regret.mean == 0.0
    paired = result.paired_first_minus_second
    first = [r.outcome.price for r in projection.rounds if r.key.format == "first_price"]
    other = [r.outcome.price for r in projection.rounds if r.key.format == "second_price"]
    differences = [a - b for a, b in zip(first, other, strict=True)]
    assert paired.mean == pytest.approx(fmean(differences) / SCALE)
    assert paired.count == 8 and paired.ci95 is not None


def test_all_abstain_and_undefined_ratios(tmp_path):
    class Abstain:
        def decide(self, observation):
            return Action(bid=None, rationale=Rationale(rule="abstain", intended_bid=None))

    config = Experiment(seeds=(1,), rounds=2, bidders=BIDDERS, formats=("second_price",), reserve=1)
    with open_store(tmp_path / "abstain.sqlite") as store:
        result = report(replay(store.read(run(config, store, lambda *_: Abstain()))))
    summary = result.formats["second_price"]
    assert summary.benchmark is result.paired_first_minus_second is None
    assert summary.revenue.mean == summary.mock_charges == summary.mock_payouts == 0
    assert summary.sales == 0 and summary.revenue.ci95 is None
    assert summary.bid_to_value.mean is summary.truthfulness.mean is None
    assert summary.bid_to_value.undefined == summary.truthfulness.undefined == 6
    assert summary.regret.mean > 0
