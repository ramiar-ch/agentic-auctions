# Agent Auction Exchange

Run sealed-bid auctions on identical private values, then check every allocation,
mock payment and bidder observation against a local SQLite log. The exchange
works offline after installation. There are no API keys, model calls, wallets,
real transfers or servers.

## Run the comparison

Use [uv](https://docs.astral.sh/uv/) with Python 3.12 (pinned in this project).
From the project root:

```sh
uv sync --frozen
uv run auction run experiments/theory.yaml --db runs.sqlite
```

The first line of output is the run ID. Use it to audit the experiment or
get a JSON report. The default database for all commands is `runs.sqlite`.

```sh
uv run auction replay --run-id <id> --verify
uv run auction report --run-id <id> --json
```

The example runs three equilibrium bidders for 100 rounds per format. They
face the same values and tie priorities in each pair of rounds. Example with
private values `0.30`, `0.45` and `0.90`:

| Mechanism | Bids | Price | Winner's payout | Winner's profit |
| --- | --- | ---: | ---: | ---: |
| First-price | 0.20, 0.30, 0.60 | 0.60 | 0.90 | 0.30 |
| Second-price | 0.30, 0.45, 0.90 | 0.45 | 0.90 | 0.45 |

With independent uniform values on `[0, 1]`, **both average prices approach
0.50** under the continuous equilibrium benchmark. They need not match over
100 rounds. The paired difference is first-price minus second-price. Change
`seeds: [42]` to e.g. `seeds: [42, 43, 44, 45, 46]` in the example to get
95% intervals across independent seeds.

## Audit and customize

- Each run appends a new stream to the database. `replay` and `report` open it
  read-only and verify it without the YAML file or the original agents. `--verify`
  adds a verified event count. Inconsistent or incomplete runs exit nonzero.
- Treat the database and exported reports as private. The log includes
  observations, all bids and private values, not just what each bidder can see.
- See [experiment design](docs/experiment-design.md) for the configuration,
  feedback rules, event sequence, assumptions and metric definitions.

## Development

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
uv build
```

The suite includes property tests for auction incentives, isolated SQLite
fixtures for log and accounting failures, an end-to-end CLI check and a
multi-seed revenue simulation separate from the demo.
