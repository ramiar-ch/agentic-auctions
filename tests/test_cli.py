import json
import sys
from pathlib import Path

import pytest

from agentic_auctions.cli import main

THEORY = Path(__file__).parents[1] / "experiments" / "theory.yaml"


def test_demo_verifies_and_reports_without_original_config(tmp_path, monkeypatch, capsys):
    db = tmp_path / "runs.sqlite"
    config = tmp_path / "demo.yaml"
    config.write_text(THEORY.read_text())

    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["auction", *args, "--db", str(db)])
        main()
        return capsys.readouterr().out

    output = invoke("run", str(config))
    header, summary = output.split("\n", 1)
    run_id = header.removeprefix("Run ID: ")
    config.write_text("invalid: true")
    audit = invoke("replay", "--run-id", run_id, "--verify")
    assert "Verified " in audit and audit.endswith(summary)
    report = json.loads(invoke("report", "--run-id", run_id, "--json"))
    assert report["run_id"] == run_id
    assert report["rounds"] == 200 and report["decisions"] == 600
    assert report["paired_first_minus_second"]["ci95"] is None
    assert report["formats"]["first_price"]["benchmark"] == 0.5
    assert report["formats"]["second_price"]["regret"]["mean"] == 0


def test_invalid_request_does_not_create_database(tmp_path, monkeypatch):
    path = tmp_path / "missing.sqlite"
    config = tmp_path / "bad.yaml"
    config.write_text("rounds: -1")
    for command in (["run", str(config)], ["replay", "--run-id", "unknown"]):
        monkeypatch.setattr(sys, "argv", ["auction", *command, "--db", str(path)])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 2
        assert not path.exists()
