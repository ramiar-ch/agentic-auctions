import sqlite3
from dataclasses import asdict

import pytest

from agentic_auctions.agents import Baseline
from agentic_auctions.analytics import report
from agentic_auctions.config import Bidder, Experiment
from agentic_auctions.events import RoundClosed
from agentic_auctions.exchange import Outcome
from agentic_auctions.replay import replay
from agentic_auctions.runner import run
from agentic_auctions.store import open_store


@pytest.fixture
def config():
    return Experiment(
        seeds=(8, 13),
        rounds=3,
        bidders=(
            Bidder(id="a", strategy="truthful"),
            Bidder(id="b", strategy="random"),
            Bidder(id="c", strategy="equilibrium"),
        ),
        feedback="all_bids",
        formats=("second_price", "first_price"),
    )


def test_repeat_and_replay_without_live_dependencies(tmp_path, config, monkeypatch):
    path = tmp_path / "test with spaces.sqlite"
    with open_store(path) as store:
        first = run(config, store)
        second = run(config, store)
        assert first != second
        assert list(store.read(first)) == list(store.read(second))

    def forbidden(*args):
        pytest.fail("replay performed a live operation")

    monkeypatch.setattr(Baseline, "decide", forbidden)
    monkeypatch.setattr("random.Random.randint", forbidden)
    monkeypatch.setattr("random.Random.shuffle", forbidden)
    monkeypatch.setattr("agentic_auctions.runner.authorize", forbidden)
    before = path.read_bytes()
    with open_store(path, readonly=True) as store:
        projection = replay(store.read(first))
        assert len(projection.rounds) == 12 and projection.decisions == 36
        assert asdict(report(projection)) == asdict(report(replay(store.read(second))))
        with pytest.raises(ValueError, match="run not found"):
            replay(store.read("absent"))
    assert path.read_bytes() == before


def test_incomplete_and_inconsistent_logs(tmp_path, config):
    path = tmp_path / "test.sqlite"
    with open_store(path) as store:
        events = list(store.read(run(config, store)))
    before = path.read_bytes()
    i = next(i for i, e in enumerate(events) if e.data.kind == "RoundClosed")
    with pytest.raises(ValueError, match=f"sequence {i + 1}: incomplete log"):
        replay(events[:i])
    with pytest.raises(ValueError, match=f"sequence {i + 1}: expected RoundClosed"):
        replay(events[:i] + events[i + 1 :])
    with pytest.raises(ValueError, match="expected ExperimentEnded"):
        replay(events[:-1])
    with pytest.raises(ValueError, match="after ExperimentEnded"):
        replay(events + events[-1:])

    def replace(index, data):
        altered = events.copy()
        altered[index] = events[index].model_copy(update={"data": data})
        return altered

    with pytest.raises(ValueError, match=f"sequence {i + 1}: clearing mismatch"):
        replay(replace(i, RoundClosed(outcome=Outcome(winner=None, price=0))))
    payment = events[i + 1].data
    with pytest.raises(ValueError, match=f"sequence {i + 2}: expected"):
        replay(replace(i + 1, payment.model_copy(update={"amount": payment.amount + 1})))
    obs = events[3].data
    fake = obs.observation.model_copy(update={"horizon": 500})
    with pytest.raises(ValueError, match="sequence 4: incorrect observation"):
        replay(replace(3, obs.model_copy(update={"observation": fake})))
    assert path.read_bytes() == before


def test_store_rejects_gaps_and_invalid_versions(tmp_path, config):
    with open_store(tmp_path / "clean.sqlite") as store:
        first = next(store.read(run(config, store)))
    path = tmp_path / "damaged.sqlite"
    db = sqlite3.connect(path)
    try:
        db.execute("CREATE TABLE events(run_id TEXT, sequence INTEGER, event TEXT)")
        db.executemany(
            "INSERT INTO events VALUES (?, ?, ?)",
            [
                ("gap", 1, first.model_dump_json()),
                ("gap", 3, first.model_dump_json()),
                (
                    "invalid",
                    1,
                    first.model_dump_json().replace('"schema_version":1', '"schema_version":2'),
                ),
            ],
        )
        db.commit()
    finally:
        db.close()
    with open_store(path, readonly=True) as store:
        with pytest.raises(ValueError, match="missing sequence 2"):
            replay(store.read("gap"))
        with pytest.raises(ValueError, match="invalid event at sequence 1"):
            replay(store.read("invalid"))
