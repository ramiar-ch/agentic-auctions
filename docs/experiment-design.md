# Experiment design

## Inputs and units

The CLI validates an entire YAML experiment before creating its database.
Unknown, duplicate or unsupported settings fail rather than selecting a default
experiment. See [theory.yaml](../experiments/theory.yaml) for a complete run.

| Field | Meaning |
| --- | --- |
| `formats` | One or both of `first_price`, `second_price`, without duplicates. Default: both. |
| `seeds` | Required list of distinct nonnegative integer seeds. |
| `rounds` | Required positive integer per format per seed. |
| `bidders` | At least two entries, each with a unique `id`, a `strategy`, and optional `version` (`v1`). The group size is the roster length. |
| `uniform` | `low` and `high` in whole units or plain decimals, defaults 0 and 1. Independent draws on the inclusive integer grid after conversion. |
| `reserve` | Nonnegative minimum qualifying bid, default 0. |
| `tie_rule` | `random` (default) or `roster` (earliest roster position wins). |
| `feedback` | `winner_only`, `winner_and_price` (default), or `all_bids`. |
| `reveal_ids` | Default false. Enable only with `all_bids` to include bidder IDs. |
| `announce_horizon` | Default true. Set false to withhold the total round count; it does not change stopping time. |

One unit is 1,000,000 ticks. Write amounts as `0.000001`, `0.75` or `1`, for
example. The loader converts them directly from decimal text and rejects more
than six decimal places. The resolved config, Python API, observations, actions,
log and accounting all use integer ticks. Reported monetary metrics are in
units; the terminal rounds for display. Ratios are fractions, not percentages.

## Sealed decisions

The fixed group starts fresh for every seed and mechanism. The runner separates
the random streams for value draws, tie priority and each bidder. It resets
them between formats, so changing bidder behavior cannot change the paired
value schedule. Each round's observations are frozen before collecting any
actions. They contain only the recipient's value, public rules, round number,
optional horizon and the permitted feedback from the immediately preceding
round. A stateful agent could remember older observations; the baselines do not.

`winner_only` reveals the recipient's win flag. `winner_and_price` adds the
clearing price, or null on no sale. `all_bids` also includes bids and abstentions.
Anonymous feedback sorts by amount, not roster order. Identified feedback uses
the roster. No mode exposes other valuations, current bids, random seeds or
running balances.

- `truthful` bids the private value `v`.
- `equilibrium` in second-price bids `v`. In first-price it bids
  `floor((n - 1) * v / n)` ticks; a nonzero reserve or lower bound is rejected
  for this first-price rule. This is a discretization of a continuous benchmark.
- `random` draws uniformly from the integer ticks between zero and `v`.

The agent returns a bid and a structured rationale. Null means abstention;
zero is a valid bid. The engine permits overbidding and does not use rationales
to change bids. An invalid action records the rejection and experiment failure;
it is never counted as an abstention.

## Clearing, accounting and replay

The highest qualifying bid wins, using the logged priority for ties. In
first-price the winner pays its bid. In second-price the winner pays the
greater of the reserve and the highest rival bid, including a tied maximum.
A sole qualifier pays the reserve in second-price. With no qualifying bids,
no allocation occurs and revenue is zero.

The SQLite `events` table is the source of truth. Each run starts with
`ExperimentStarted` (resolved config and software version), then each round
commits atomically in this order:

1. `RoundOpened` with the priority order and `ValuesAssigned` for the group.
2. All `ObservationSent`, then `ActionReceived` for every bidder.
3. One `BidAccepted` with a mock authorization capped at each non-null bid.
4. `RoundClosed` records allocation and price before any transfer.
5. On a sale, `PaymentSettled` charges the winner and `PayoutSent` pays its
   private value from the treasury. `AuthorizationReleased` frees the losing
   caps and any unused part of the winner's cap. Releases are not transfers.

An exact batch retry at the same position is a no-op. Conflicting writes fail.
References are unique within the run. Timestamps are UTC; order comes from
`(run_id, sequence)`. A complete stream ends with `ExperimentEnded`.

`run`, `replay` and `report` use the same projection. It checks event order,
round context, paired values and priorities, observation visibility, accepted
bids against recorded actions, clearing, receipts and cash reconciliation.
Errors stop at the first inconsistency. Replay uses the log, not a fresh
simulation. It does not judge an agent's rationale, prove that a draw came from
the seed or establish authenticity if someone replaced the entire database.

## Reading the metrics

- **Revenue** is price per round including zero for no sale. For the competitive
  uniform `[0, V]` baseline the benchmark is `(n - 1) / (n + 1) * V`. The gap is
  observed minus expected. Reserves, positive lower bounds, non-equilibrium
  strategies or abstentions suppress that comparison. A low price alone is not
  evidence of collusion.
- **Efficiency** is winner value divided by highest value (zero on no sale).
  A zero denominator is undefined. **Bid / value** excludes abstentions and
  zero values. **Truthfulness** in second-price is the fraction of submitted
  bids equal to value, including valid zero bids.
- **Profit** is the winner's value less price, zero otherwise. **Regret** is
  best achievable profit against the actual rival bids minus realized profit.
  Abstaining guarantees zero. In first-price, winning requires the higher of
  reserve and top rival bid, plus one tick if a rival wins that tie. In
  second-price the payment threshold does not require the extra tick.
  Both measures average across decisions, including abstentions.
- **Cash flow** reports total charges, payouts and net treasury delta separately
  from mean revenue. The sum of bidder profits and the treasury delta is zero.
- **Sampling** uses a two-sided Student t interval over seed-level mean revenues
  and, for the paired comparison, over within-seed differences of those means.
  The independent sample size is the number of seeds, not the number of rounds.
  One seed produces no interval. JSON uses `null` for unavailable metrics and
  reports valid `count` and `undefined` counts. The terminal shows valid/total.
