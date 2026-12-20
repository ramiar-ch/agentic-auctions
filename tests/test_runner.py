from collections import defaultdict

import pytest

from agentic_auctions.agents import Action, Rationale
from agentic_auctions.config import Bidder, Experiment
from agentic_auctions.events import ValuesAssigned
from agentic_auctions.runner import InvalidAction, run
from agentic_auctions.store import open_store

BIDDERS = tuple(Bidder(id=b, strategy="random") for b in ("a", "b", "c"))


@pytest.mark.parametrize(
    ("feedback", "reveal_ids"),
    [("winner_only", False), ("winner_and_price", False), ("all_bids", True), ("all_bids", False)],
)
def test_agent_visibility_and_isolation(tmp_path, feedback, reveal_ids):
    seen = defaultdict(list)
    bids = {"a": 20, "b": None, "c": 0}

    class Recorder:
        def __init__(self, bidder, rng):
            self.id = bidder.id
            self.history = []
            seen[self.id].append(self.history)

        def decide(self, observation):
            self.history.append(observation)
            bid = bids[self.id]
            return Action(bid=bid, rationale=Rationale(rule="fixed", intended_bid=bid))

    config = Experiment(
        seeds=(1, 2),
        bidders=BIDDERS,
        rounds=2,
        feedback=feedback,
        reveal_ids=reveal_ids,
        announce_horizon=False,
    )
    with open_store(tmp_path / "run.sqlite") as store:
        run_id = run(config, store, Recorder)
        draws = [e.data.values for e in store.read(run_id) if isinstance(e.data, ValuesAssigned)]
    assert draws[:2] == draws[2:4] and draws[4:6] == draws[6:]
    assert draws[:2] != draws[4:6]
    for bidder, histories in seen.items():
        assert len(histories) == 4
        for i, (first, second) in enumerate(histories):
            assert first.previous is None
            assert first.value == draws[2 * i][bidder]
            assert second.value == draws[2 * i + 1][bidder]
            assert first.horizon is second.horizon is None
            assert (
                not {"seed", "tie_order", "values", "balances", "bids"} & first.model_dump().keys()
            )
            previous = second.previous
            assert previous.won == (bidder == "a")
            price = 20 if second.format == "first_price" else 0
            assert previous.price == (None if feedback == "winner_only" else price)
            if feedback != "all_bids":
                assert not previous.bids
            elif reveal_ids:
                assert {b.bidder: b.bid for b in previous.bids} == bids
            else:
                assert all(b.bidder is None for b in previous.bids)
                assert [b.bid for b in previous.bids] == [None, 0, 20]


def test_invalid_action_records_failure_not_abstention(tmp_path):
    class Invalid:
        def decide(self, observation):
            return {"bid": -1}

    config = Experiment(seeds=(1,), bidders=BIDDERS, rounds=1)
    with open_store(tmp_path / "run.sqlite") as store:
        with pytest.raises(InvalidAction, match="valid action") as exc:
            run(config, store, lambda *_: Invalid())
        run_id = str(exc.value).split(",")[0].split()[1]
        events = list(store.read(run_id))
        assert [e.data.kind for e in events[-2:]] == ["BidRejected", "ExperimentFailed"]
        assert events[-2].actor == "a"
        assert not any(e.data.kind in ("RoundClosed", "BidAccepted") for e in events)
