import re
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

SCALE = 1_000_000
type Amount = Annotated[int, Field(strict=True, ge=0)]
type Positive = Annotated[int, Field(strict=True, gt=0)]
type Format = Literal["first_price", "second_price"]
type BidderId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Uniform(Model):
    low: Amount = 0
    high: Amount = SCALE

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.high <= self.low:
            raise ValueError("uniform.high must exceed uniform.low")
        return self


class Bidder(Model):
    id: BidderId
    strategy: Literal["truthful", "equilibrium", "random"]
    version: Literal["v1"] = "v1"


class Experiment(Model):
    formats: tuple[Format, ...] = ("first_price", "second_price")
    seeds: tuple[Amount, ...]
    rounds: Positive
    bidders: tuple[Bidder, ...] = Field(min_length=2)
    uniform: Uniform = Uniform()
    reserve: Amount = 0
    tie_rule: Literal["random", "roster"] = "random"
    feedback: Literal["winner_only", "winner_and_price", "all_bids"] = "winner_and_price"
    reveal_ids: StrictBool = False
    announce_horizon: StrictBool = True

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(b.id for b in self.bidders)

    @model_validator(mode="after")
    def conditions(self) -> Self:
        for field, items in (
            ("formats", self.formats),
            ("seeds", self.seeds),
            ("bidder IDs", self.ids),
        ):
            if not items or len(set(items)) != len(items):
                raise ValueError(f"{field} must be nonempty and unique")
        if self.reveal_ids and self.feedback != "all_bids":
            raise ValueError("reveal_ids requires all_bids feedback")
        if (
            "first_price" in self.formats
            and (self.reserve or self.uniform.low)
            and any(b.strategy == "equilibrium" for b in self.bidders)
        ):
            raise ValueError("first-price equilibrium requires zero reserve and uniform.low = 0")
        return self


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        result = super().construct_mapping(node, deep=deep)
        if len(result) != len(node.value):
            raise ValueError(f"duplicate YAML key at {node.start_mark}")
        return result


# Avoid YAML 1.1 octal/sexagesimal integers and a float round-trip for amounts.
_Loader.add_constructor(
    "tag:yaml.org,2002:int",
    lambda loader, node: int(node.value) if re.fullmatch(r"[0-9]+", node.value) else node.value,
)
_Loader.add_constructor("tag:yaml.org,2002:float", lambda loader, node: node.value)


def to_ticks(value: object) -> int:
    whole, dot, fraction = str(value).partition(".")
    if not re.fullmatch(r"[0-9]+", whole) or (dot and not re.fullmatch(r"[0-9]{1,6}", fraction)):
        raise ValueError(f"expected a nonnegative amount with at most 6 decimals, got {value!r}")
    return int(whole) * SCALE + int(fraction.ljust(6, "0"))


def load_experiment(path: Path) -> Experiment:
    raw = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)
    if not isinstance(raw, dict):
        raise ValueError("expected a YAML experiment mapping")
    if "reserve" in raw:
        raw["reserve"] = to_ticks(raw["reserve"])
    uniform = raw.get("uniform")
    if isinstance(uniform, dict):
        for key in ("low", "high"):
            if key in uniform:
                uniform[key] = to_ticks(uniform[key])
    return Experiment.model_validate(raw)
