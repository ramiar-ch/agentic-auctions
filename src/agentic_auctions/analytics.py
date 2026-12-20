from collections import defaultdict
from dataclasses import dataclass
from math import sqrt
from statistics import fmean, stdev

from scipy.special import stdtrit

from .config import SCALE, Experiment, Format
from .exchange import RoundResult
from .replay import CashFlow, Projection


@dataclass(frozen=True)
class Metric:
    mean: float | None
    count: int
    undefined: int = 0
    ci95: tuple[float, float] | None = None


@dataclass(frozen=True)
class Summary:
    rounds: int
    sales: int
    revenue: Metric
    benchmark: float | None
    benchmark_gap: float | None
    efficiency: Metric
    bid_to_value: Metric
    truthfulness: Metric | None
    profit: Metric
    regret: Metric
    profit_by_bidder: dict[str, float]
    mock_charges: float
    mock_payouts: float
    treasury_delta: float


@dataclass(frozen=True)
class Report:
    rounds: int
    decisions: int
    seeds: tuple[int, ...]
    formats: dict[Format, Summary]
    paired_first_minus_second: Metric | None


def _ratio(values: list[float], total: int) -> Metric:
    return Metric(fmean(values) if values else None, len(values), total - len(values))


def _across_seeds(means: list[float], count: int) -> Metric:
    average = fmean(means)
    interval = None
    if len(means) > 1:
        critical = float(stdtrit(len(means) - 1, 0.975))
        radius = critical * stdev(means) / sqrt(len(means))
        interval = (average - radius, average + radius)
    return Metric(average, count, ci95=interval)


def benchmark(config: Experiment, format: Format) -> float | None:
    if config.reserve or config.uniform.low:
        return None
    for bidder in config.bidders:
        if bidder.strategy == "random" or (
            format == "first_price" and bidder.strategy != "equilibrium"
        ):
            return None
    n = len(config.bidders)
    return (n - 1) * config.uniform.high / ((n + 1) * SCALE)


def best_profit(result: RoundResult, bidder: str, reserve: int) -> int:
    """Best ex-post profit in ticks against the fixed rival bids, including abstention."""
    rivals = {b: amount for b, amount in result.bids.items() if b != bidder}
    threshold = max(reserve, max(rivals.values(), default=0))
    if result.key.format == "first_price":
        # Matching the best rival fails only if a tied rival has higher priority.
        earlier = result.tie_order[: result.tie_order.index(bidder)]
        if any(rivals.get(b) == threshold for b in earlier):
            threshold += 1
    return max(0, result.values[bidder] - threshold)


def _summarize(
    config: Experiment, format: Format, results: list[RoundResult], cash: CashFlow
) -> tuple[Summary, dict[int, float]]:
    prices: dict[int, list[int]] = defaultdict(list)
    efficiencies, ratios, truths = [], [], []
    profits = dict.fromkeys(config.ids, 0)
    regret = 0
    sales = 0
    for result in results:
        winner, price = result.outcome.winner, result.outcome.price
        sales += int(winner is not None)
        prices[result.key.seed].append(price)
        maximum = max(result.values.values())
        if maximum:
            efficiencies.append(result.values[winner] / maximum if winner else 0.0)
        for bidder, value in result.values.items():
            bid = result.bids.get(bidder)
            if bid is not None:
                if value:
                    ratios.append(bid / value)
                truths.append(float(bid == value))
            profit = value - price if bidder == winner else 0
            profits[bidder] += profit
            regret += best_profit(result, bidder, config.reserve) - profit

    if sum(profits.values()) + cash.treasury != 0:
        raise ValueError(f"{format}: bidder and treasury deltas do not balance")
    rounds = len(results)
    decisions = rounds * len(config.ids)
    means = {seed: fmean(group) / SCALE for seed, group in prices.items()}
    expected = benchmark(config, format) if len(truths) == decisions else None
    revenue = _across_seeds(list(means.values()), rounds)
    gap = fmean(means.values()) - expected if expected is not None else None
    summary = Summary(
        rounds=rounds,
        sales=sales,
        revenue=revenue,
        benchmark=expected,
        benchmark_gap=gap,
        efficiency=_ratio(efficiencies, rounds),
        bid_to_value=_ratio(ratios, decisions),
        truthfulness=_ratio(truths, decisions) if format == "second_price" else None,
        profit=Metric(sum(profits.values()) / (decisions * SCALE), decisions),
        regret=Metric(regret / (decisions * SCALE), decisions),
        profit_by_bidder={b: p / SCALE for b, p in profits.items()},
        mock_charges=cash.charges / SCALE,
        mock_payouts=cash.payouts / SCALE,
        treasury_delta=cash.treasury / SCALE,
    )
    return summary, means


def report(projection: Projection) -> Report:
    config = projection.config
    summaries: dict[Format, Summary] = {}
    means: dict[Format, dict[int, float]] = {}
    for format in config.formats:
        group = [r for r in projection.rounds if r.key.format == format]
        summaries[format], means[format] = _summarize(
            config, format, group, projection.cash[format]
        )
    paired = None
    if len(config.formats) == 2:
        differences = [means["first_price"][s] - means["second_price"][s] for s in config.seeds]
        paired = _across_seeds(differences, len(differences))
    return Report(len(projection.rounds), projection.decisions, config.seeds, summaries, paired)
