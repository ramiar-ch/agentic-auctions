import argparse
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

import yaml

from .analytics import Metric, Report, report
from .config import load_experiment
from .replay import replay
from .runner import run
from .store import open_store


def _number(number: float | None) -> str:
    return f"{number:.6f}" if number is not None else "n/a"


def _metric(metric: Metric | None) -> str:
    if metric is None:
        return "n/a"
    return f"{_number(metric.mean)} ({metric.count}/{metric.count + metric.undefined})"


def _interval(metric: Metric) -> str:
    if metric.ci95 is None:
        return "n/a"
    low, high = metric.ci95
    return f"[{low:.6f}, {high:.6f}]"


def table(result: Report) -> str:
    formats = result.formats
    summaries = list(formats.values())
    rows = {
        "Sales / rounds": [f"{s.sales} / {s.rounds}" for s in summaries],
        "Mean revenue": [_metric(s.revenue) for s in summaries],
        "Benchmark": [
            _number(s.benchmark) if s.benchmark is not None else "non-benchmark" for s in summaries
        ],
        "Revenue - benchmark": [_number(s.benchmark_gap) for s in summaries],
        "Efficiency": [_metric(s.efficiency) for s in summaries],
        "Bid / value": [_metric(s.bid_to_value) for s in summaries],
        "Truthfulness": [_metric(s.truthfulness) for s in summaries],
        "Profit / decision": [_metric(s.profit) for s in summaries],
        "Regret / decision": [_metric(s.regret) for s in summaries],
        "Mock charges": [_number(s.mock_charges) for s in summaries],
        "Mock payouts": [_number(s.mock_payouts) for s in summaries],
        "Treasury delta": [_number(s.treasury_delta) for s in summaries],
    }
    if len(result.seeds) > 1:
        rows["Revenue 95% CI"] = [_interval(s.revenue) for s in summaries]
    lines = [
        f"{result.rounds} rounds | {result.decisions} decisions | {len(result.seeds)} seed(s)",
        f"{'Metric (valid/total)':<22}" + "".join(f"{name:>26}" for name in formats),
    ]
    for label, cells in rows.items():
        lines.append(f"{label:<22}" + "".join(f"{cell:>26}" for cell in cells))
    paired = result.paired_first_minus_second
    if paired:
        lines.append(f"Paired revenue (first - second): {_number(paired.mean)}")
        if paired.ci95:
            lines.append(f"Paired 95% CI: {_interval(paired)}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="auction", description="Offline agent auction exchange")
    commands = parser.add_subparsers(dest="command", required=True)
    launch = commands.add_parser("run", help="run a YAML experiment and print its report")
    launch.add_argument("config", type=Path)
    audit = commands.add_parser("replay", help="reconstruct and check a recorded experiment")
    audit.add_argument("--verify", action="store_true", help="print explicit verification status")
    summarize = commands.add_parser("report", help="summarize a verified run")
    summarize.add_argument("--json", action="store_true", help="emit machine-readable results")
    for command in (launch, audit, summarize):
        command.add_argument("--db", type=Path, default=Path("runs.sqlite"))
    for command in (audit, summarize):
        command.add_argument("--run-id", required=True)
    args = parser.parse_args()
    try:
        if args.command == "run":
            config = load_experiment(args.config)
            with open_store(args.db) as store:
                run_id = run(config, store)
        else:
            run_id = args.run_id
        with open_store(args.db, readonly=True) as store:
            projection = replay(store.read(run_id))
        result = report(projection)
    except (OSError, ValueError, sqlite3.Error, yaml.YAMLError) as exc:
        parser.error(str(exc))

    if args.command == "report" and args.json:
        print(json.dumps({"run_id": run_id, **asdict(result)}, indent=2, allow_nan=False))
    else:
        print(f"Run ID: {run_id}")
        if args.command == "replay" and args.verify:
            print(f"Verified {projection.event_count} events")
        print(table(result))
