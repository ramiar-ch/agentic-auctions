import sqlite3
from dataclasses import replace
from random import Random

import pytest

from agentic_auctions.agents import Baseline
from agentic_auctions.config import Bidder, Experiment
from agentic_auctions.events import BidAccepted, Event, ExperimentEnded, Receipt
from agentic_auctions.exchange import Outcome, RoundKey
from agentic_auctions.payments import expected_receipts
from agentic_auctions.runner import play_round
from agentic_auctions.store import open_store


def example(format, reserve=0):
    values = {"a": 300_000, "b": 450_000, "c": 900_000}
    strategy = "truthful" if reserve else "equilibrium"
    bidders = tuple(Bidder(id=b, strategy=strategy) for b in values)
    config = Experiment(bidders=bidders, rounds=1, seeds=(1,), reserve=reserve)
    agents = {b.id: Baseline(b, Random(1)) for b in bidders}
    events = []
    key = RoundKey(seed=1, format=format, number=1)
    result = play_round(config, key, agents, values, config.ids, None, events)
    return result, events


@pytest.mark.parametrize(
    ("format", "bids", "price", "profit"),
    [
        ("first_price", [200_000, 300_000, 600_000], 600_000, 300_000),
        ("second_price", [300_000, 450_000, 900_000], 450_000, 450_000),
    ],
)
def test_worked_example_and_releases(format, bids, price, profit):
    result, events = example(format)
    assert list(result.bids.values()) == bids
    assert result.outcome == Outcome(winner="c", price=price)
    close = next(i for i, e in enumerate(events) if e.data.kind == "RoundClosed")
    caps = {
        e.data.authorization: e.data.bid for e in events[:close] if isinstance(e.data, BidAccepted)
    }
    assert len(caps) == 3
    assert not any(isinstance(e.data, Receipt) for e in events[:close])
    transfers = []
    for event in events[close + 1 :]:
        receipt = event.data
        if receipt.kind != "AuthorizationReleased":
            assert event.actor == "c"
            transfers.append(receipt.amount)
        if receipt.kind != "PayoutSent":
            caps[receipt.authorization] -= receipt.amount
    charge, payout = transfers
    assert (charge, payout, payout - charge) == (price, 900_000, profit)
    assert all(unused == 0 for unused in caps.values())
    with pytest.raises(ValueError, match="authorization"):
        list(expected_receipts(replace(result, outcome=Outcome(winner="c", price=900_001))))


def test_unsold_round_only_releases_authorizations():
    result, events = example("second_price", reserve=950_000)
    assert result.outcome.winner is None
    receipts = [e for e in events if isinstance(e.data, Receipt)]
    assert all(e.data.kind == "AuthorizationReleased" for e in receipts)
    assert {e.actor: e.data.amount for e in receipts} == result.bids


def test_atomic_retry_and_append_only(tmp_path):
    path = tmp_path / "events.sqlite"
    _, batch = example("second_price")
    with open_store(path) as store:
        end = store.append("run", 1, batch)
        assert store.append("run", 1, batch) == end
        with pytest.raises(ValueError, match="conflict"):
            store.append("run", 1, [batch[-1]])
        with pytest.raises(sqlite3.IntegrityError):
            store.append("run", end, [Event(data=ExperimentEnded()), batch[-1]])
        assert list(store.read("run")) == batch

    db = sqlite3.connect(path)
    try:
        for sql in ("DELETE FROM events", "UPDATE events SET sequence = 9999"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                db.execute(sql)
    finally:
        db.close()
