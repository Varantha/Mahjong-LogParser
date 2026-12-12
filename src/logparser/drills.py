"""The drill engine: draws each drill in the drill catalogue from the whole hand store.

The drill catalogue (drills.toml) is configuration, so drills can be added or retuned
without code changes (see docs/adr/0001). A drill names its pool: the hands it may take,
described by their plain values and tags. It may keep quotas for rarer pool hands, split every
part by a share of hands that meet a condition, and add yakuman extras. Yakuman hands are the
engine's own business: the base of a drill, its quotas and the rest of its pool, never takes
one, and only its yakuman extras do. Each part of a drill draws at random from the hands of
every year of logs at once. A drill is never shrunk to fit: a part of its base that the whole
hand store leaves short is made up from the drill's other parts, so the drill falls short only
when its whole pool does.
"""

import random
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache
from operator import itemgetter
from pathlib import Path

from logparser.plain_values import PLAIN_VALUE_NAMES
from logparser.recalculation import points
from logparser.tags import TAGS, YAKU_LOSING_A_HAN_WHEN_OPEN

CATALOGUE_PATH = Path(__file__).with_name("drills.toml")
TAGS_CONDITION = "tags"  # the name of a condition on a hand's tags
# A condition on a fact the engine works out of a hand for selection only. It is no tag, so it is not in the
# bundle: the hand holds a yaku worth 1 han less when open, and being open or closed instead would change
# the hand's points.
KUISAGARI_CHANGES_POINTS = "kuisagariChangesPoints"
CONDITION_NAMES = frozenset({*PLAIN_VALUE_NAMES, TAGS_CONDITION, KUISAGARI_CHANGES_POINTS})
YAKUMAN_TIER = "yakuman"  # the limit tier of a hand with a yakuman; a kazoe yakuman has a tier of its own
DRILL_FIELDS = frozenset({"key", "target", "pool", "quotas", "split", "yakuman"})
QUOTA_FIELDS = frozenset({"share", "count", "where"})
SPLIT_FIELDS = frozenset({"share", "where"})
YAKUMAN_FIELDS = frozenset({"count", "where"})


class CatalogueError(ValueError):
    """The drill catalogue asks for something the drill engine cannot follow."""


@dataclass(frozen=True)
class Conditions:
    """Conditions on a hand's plain values and tags. A hand meets them when it meets every one.

    A condition names a plain value, or `tags`, and gives one value or a list of them. A hand
    meets it when its value is one of them; for yaku, call types and tags, which hold several
    values, when it holds any of them.
    """

    wanted: dict = field(default_factory=dict)  # by plain value name or `tags`: the value or values wanted

    def met_by(self, values: dict) -> bool:
        """Whether a hand with these `values` (see _condition_values) meets every condition."""
        return all(_holds(values[name], wanted) for name, wanted in self.wanted.items())

    def __str__(self) -> str:
        return ", ".join(f"{name} = {'/'.join(map(str, _listed(wanted)))}"
                         for name, wanted in self.wanted.items()) or "any hand"


def _condition_values(hand: dict) -> dict:
    """What conditions read of a hand record: each plain value, its tags, and the facts worked out of it for
    selection only, by name."""
    plain = hand["plainValues"]
    # The values that hold several are tuples, so hands that read alike can be grouped by what they read.
    return {**plain, "yaku": tuple(plain["yaku"]), "callTypes": tuple(plain["callTypes"]),
            TAGS_CONDITION: tuple(hand["tags"]), KUISAGARI_CHANGES_POINTS: _kuisagari_changes_points(plain)}


def _kuisagari_changes_points(plain: dict) -> bool:
    """The hand holds `lost` yaku worth 1 han less when open, and scored the other way, open if it is closed
    or closed if it is open, with that many han more or fewer, it would be worth other points."""
    lost = len(YAKU_LOSING_A_HAN_WHEN_OPEN.intersection(plain["yaku"]))
    if not lost:
        return False
    other_han = max(plain["han"] + lost if plain["open"] else plain["han"] - lost, 1)
    return _points(other_han, plain["fu"], plain["dealer"], plain["tsumo"]) != _points(
        plain["han"], plain["fu"], plain["dealer"], plain["tsumo"])


@cache
def _points(han: int, fu: int, dealer: bool, tsumo: bool) -> int:
    return points(han=han, fu=fu, dealer=dealer, tsumo=tsumo)


def _listed(wanted) -> list:
    return wanted if isinstance(wanted, list) else [wanted]


def _holds(value, wanted) -> bool:
    wanted = _listed(wanted)
    if isinstance(value, tuple):
        return any(held in wanted for held in value)
    return value in wanted


@dataclass(frozen=True)
class Part:
    """A share of a drill: how many hands it wants, and which hands it may take."""

    name: str
    wanted: int
    takes: Callable[[dict], bool]  # given a hand's condition values


@dataclass(frozen=True)
class Quota:
    """Hands of a drill kept for the pool hands that also meet `where`, so they appear more often than in real
    games: a share of the drill's target, or a count of hands."""

    where: Conditions
    share: float | None = None
    count: int | None = None

    def hands(self, target: int) -> int:
        return self.count if self.count is not None else _hands(self.share, target)


@dataclass(frozen=True)
class Split:
    """A share of every part of a drill kept for the hands that also meet `where`, so a drill can hold
    the same share of, say, dealer hands in every cell without writing each cell twice."""

    share: float
    where: Conditions


@dataclass(frozen=True)
class YakumanExtra:
    """Yakuman hands that meet `where`, drawn on top of the drill's target. `count` is hands, not a share."""

    count: int
    where: Conditions


@dataclass(frozen=True)
class Drill:
    """A drill in the catalogue. Each quota takes its hands first and the rest of the drill is drawn from
    the whole pool. The target is the drill's base, and no part of the base takes a hand with a yakuman
    (a kazoe yakuman is no yakuman). The yakuman extras are drawn on top, from the yakuman hands that meet
    their conditions, whatever the pool says.

    With a split, every part of the drill, each quota, the rest and each yakuman extra, becomes two: the
    split's share of its hands go to hands that also meet the split's conditions, and the others to hands
    that do not."""

    key: str
    target: int
    pool: Conditions = Conditions()
    quotas: tuple[Quota, ...] = ()
    split: Split | None = None
    yakuman: tuple[YakumanExtra, ...] = ()

    def condition_names(self) -> list[str]:
        """The names of the conditions the drill reads of a hand, besides the limit tier every drill reads."""
        wheres = [self.pool, *(quota.where for quota in self.quotas), *(extra.where for extra in self.yakuman)]
        if self.split is not None:
            wheres.append(self.split.where)
        return sorted({"limitTier", *(name for where in wheres for name in where.wanted)})

    def takes_base(self, hand: dict) -> bool:
        """Whether a hand, given as its condition values, may be in the base of the drill."""
        return hand["limitTier"] != YAKUMAN_TIER and self.pool.met_by(hand)

    def parts(self) -> list[Part]:
        """The parts of the base: each quota, then the rest of the target."""
        quotas = [Part(str(quota.where), quota.hands(self.target),
                       lambda hand, where=quota.where: self.takes_base(hand) and where.met_by(hand))
                  for quota in self.quotas]
        rest = Part("pool", self.target - sum(quota.wanted for quota in quotas), self.takes_base)
        return self._divided([*quotas, rest])

    def yakuman_parts(self) -> list[Part]:
        return self._divided([
            Part(str(extra.where), extra.count,
                 lambda hand, where=extra.where: hand["limitTier"] == YAKUMAN_TIER and where.met_by(hand))
            for extra in self.yakuman])

    def _divided(self, parts: list[Part]) -> list[Part]:
        if self.split is None:
            return parts
        where = self.split.where
        divided = []
        for part in parts:
            meeting = _hands(self.split.share, part.wanted)
            divided += [
                Part(f"{part.name}, {where}", meeting, lambda hand, part=part: part.takes(hand) and where.met_by(hand)),
                Part(f"{part.name}, not {where}", part.wanted - meeting,
                     lambda hand, part=part: part.takes(hand) and not where.met_by(hand)),
            ]
        return divided


def _hands(share: float, of: int) -> int:
    """How many of `of` hands a share is, to the nearest hand. A share is read as the decimal the catalogue
    writes, so 0.145 of 1,000 is 145 whatever the float 0.145 holds."""
    return round(Fraction(str(share)) * of)


@dataclass(frozen=True)
class Shortfall:
    """A part of a drill that the whole hand store could not fill. The drill's other parts made up what
    they could of the difference."""

    part: str
    wanted: int
    found: int
    extra: bool = False  # a yakuman extra, which the rest of the drill never makes up


@dataclass(frozen=True)
class DrawnDrill:
    """A drill's hands: its base, then its yakuman extras. A drill is never shrunk to fit the hand store: when
    the hand store holds too few hands for a part of its base, it keeps its target and its other parts make up
    the difference. Only when its whole pool is too small does it fall short, by that much. A yakuman extra
    that falls short is not made up from the base."""

    key: str
    target: int
    base_ids: list[str]
    yakuman_ids: list[str] = field(default_factory=list)
    shortfalls: list[Shortfall] = field(default_factory=list)

    @property
    def hand_ids(self) -> list[str]:
        return self.base_ids + self.yakuman_ids

    @property
    def short_by(self) -> int:
        return self.target - len(self.base_ids)


def load_catalogue(path: Path = CATALOGUE_PATH) -> list[Drill]:
    """Reads the drill catalogue, refusing any drill the engine could not follow as written."""
    with open(path, "rb") as file:
        drills = [_drill(entry) for entry in tomllib.load(file)["drill"]]
    keys = [drill.key for drill in drills]
    for key in keys:
        if keys.count(key) > 1:
            raise CatalogueError(f"drill {key!r}: more than one drill has this key")
    return drills


def _drill(entry: dict) -> Drill:
    key = entry["key"]

    def refuse(problem: str) -> CatalogueError:
        return CatalogueError(f"drill {key!r}: {problem}")

    def check_conditions(where: dict, *, yakuman_where: bool = False) -> None:
        """Refuses a condition on anything but a plain value or tags, and a tag that does not exist."""
        for name in where:
            if name not in CONDITION_NAMES:
                raise refuse(f"{name} is neither a plain value nor tags")
        if YAKUMAN_TIER in _listed(where.get("limitTier", [])) and not yakuman_where:
            raise refuse("a drill takes yakuman hands only as its yakuman extras")
        tags = _listed(where.get(TAGS_CONDITION, []))
        if unknown_tags := [tag for tag in tags if tag not in TAGS]:
            raise refuse(f"no tag is called {', '.join(unknown_tags)}")

    if unknown := sorted(set(entry) - DRILL_FIELDS):
        raise refuse(f"unknown field {', '.join(unknown)}")
    quotas = entry.get("quotas", [])
    for quota in quotas:
        if unknown := sorted(set(quota) - QUOTA_FIELDS):
            raise refuse(f"unknown quota field {', '.join(unknown)}")
        check_conditions(quota["where"])
    if not all(("share" in quota) != ("count" in quota) for quota in quotas):
        raise refuse("each of the quotas must have a share or a count of hands, not both")
    if (not all(0 <= quota.get("share", 0) <= 1 and 0 <= quota.get("count", 0) for quota in quotas)
            or sum(_quota(quota).hands(entry["target"]) for quota in quotas) > entry["target"]):
        raise refuse("each of the quotas must have a share from 0 to 1 or a count of hands from 0, "
                     "together no more than the whole drill")
    split = entry.get("split")
    if split is not None:
        if unknown := sorted(set(split) - SPLIT_FIELDS):
            raise refuse(f"unknown split field {', '.join(unknown)}")
        if not 0 <= split["share"] <= 1:
            raise refuse("the split must have a share from 0 to 1")
        check_conditions(split["where"])
    pool = entry.get("pool", {})
    check_conditions(pool)
    yakuman = entry.get("yakuman", [])
    for extra in yakuman:
        if unknown := sorted(set(extra) - YAKUMAN_FIELDS):
            raise refuse(f"unknown yakuman field {', '.join(unknown)}")
        if not isinstance(extra["count"], int) or extra["count"] < 0:
            raise refuse("each yakuman extra must have a count of hands, from 0")
        check_conditions(extra["where"], yakuman_where=True)
    return Drill(
        key=key,
        target=entry["target"],
        pool=Conditions(pool),
        quotas=tuple(_quota(quota) for quota in quotas),
        split=None if split is None else Split(split["share"], Conditions(split["where"])),
        yakuman=tuple(YakumanExtra(extra["count"], Conditions(extra["where"])) for extra in yakuman),
    )


def _quota(entry: dict) -> Quota:
    return Quota(Conditions(entry["where"]), share=entry.get("share"), count=entry.get("count"))


def draw_drills(catalogue: list[Drill], hands: Iterable[dict], *, seed: int = 0) -> list[DrawnDrill]:
    """Draws each part of each drill at random from the hands it may take. Each drill has its own random
    draw, seeded by `seed` and its key, so adding a drill to the catalogue never changes another's hands."""
    # Only a hand's ID and what its conditions read matter to a drill, so whole hand records aren't kept.
    hands = sorted(((hand["id"], _condition_values(hand)) for hand in hands), key=itemgetter(0))
    return [_draw(drill, hands, seed) for drill in catalogue]


def _draw(drill: Drill, hands: list[tuple[str, dict]], seed: int) -> DrawnDrill:
    rng = random.Random(f"{seed}/{drill.key}")
    groups = _groups(hands, drill.condition_names())
    base, extras, shortfalls = [], [], []
    taken = set()

    def draw(wanted: int, takes: Callable[[dict], bool], into: list[str]) -> int:
        drawn = _take(wanted, takes, groups, taken, rng)
        into += drawn
        taken.update(drawn)
        return len(drawn)

    for part in drill.parts():
        if (found := draw(part.wanted, part.takes, base)) < part.wanted:
            shortfalls.append(Shortfall(part.name, part.wanted, found))
    # Together the parts take the whole pool, so the pool hands left are the other parts' hands.
    draw(drill.target - len(base), drill.takes_base, base)
    for part in drill.yakuman_parts():
        if (found := draw(part.wanted, part.takes, extras)) < part.wanted:
            shortfalls.append(Shortfall(part.name, part.wanted, found, extra=True))
    return DrawnDrill(drill.key, drill.target, sorted(base), sorted(extras), shortfalls)


def _groups(hands: list[tuple[str, dict]], names: list[str]) -> list[tuple[dict, list[str]]]:
    """The hands that read alike to a drill, those with the same value of each of the `names` of conditions
    the drill reads, as (those values, the IDs of the hands in ID order). A part is then asked once of each
    group, not of each hand."""
    read = itemgetter(*names) if len(names) > 1 else (lambda values: (values[names[0]],))
    by_values = {}
    for hand_id, values in hands:
        by_values.setdefault(read(values), []).append(hand_id)
    return [(dict(zip(names, held)), hand_ids) for held, hand_ids in by_values.items()]


def _take(wanted: int, takes: Callable[[dict], bool], groups: list[tuple[dict, list[str]]], taken: set[str],
          rng: random.Random) -> list[str]:
    """Draws up to `wanted` of the hands in `groups` that `takes` accepts and the drill hasn't `taken` already."""
    if wanted <= 0:
        return []
    candidates = [hand_id for values, hand_ids in groups if takes(values) for hand_id in hand_ids
                  if hand_id not in taken]
    return candidates if len(candidates) <= wanted else rng.sample(candidates, wanted)
