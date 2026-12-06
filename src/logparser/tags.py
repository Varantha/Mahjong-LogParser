"""Tags: named facts derived from a hand, often a trap a player could fall into.

A hand's tags are a list of stable string keys owned by the trainer bundle
contract. Players never see them before answering; the trainer may show them
afterwards, as the lesson. Plain values such as han, fu or yaku are never tags:
drills filter on those directly.

Each tag is worked out from the hand record alone, plain values included, and
the tag settings, which hold the thresholds the first milestone tunes. To add a
tag, write a function that takes a hand record and the tag settings and says
whether the hand has the tag, list it in TAGS under its key, and add the key to
the schema's `tagKey` enum.
"""

from dataclasses import dataclass

from logparser.recalculation import points
from logparser.tiles import kinds

# Yaku worth 1 han less when the hand is open (kuisagari).
YAKU_LOSING_A_HAN_WHEN_OPEN = frozenset({"sanshoku-doujun", "ittsu", "chanta", "junchan", "honitsu", "chinitsu"})

# Yaku whose hands always score the same fu, so their fu can't be miscounted (knife-edge-fu).
FIXED_FU_YAKU = frozenset({"chiitoitsu", "pinfu"})

# At 5 han a hand is mangan or more whatever its fu, so high-fu goes only to hands with this many han or fewer.
HIGH_FU_MOST_HAN = 4

# A dora indicator names the next tile of its kind as dora. These indicators wrap round to the first.
WRAPAROUND_DORA = {"9m": "1m", "9p": "1p", "9s": "1s", "4z": "1z", "7z": "5z"}  # North names East, Chun names Haku


# The kinds of fork an ambiguous-wait hand can hold, each a tag of its own (see _kind_of_fork).
KINDS_OF_FORK = ("hidden-wait-fu", "triplet-or-sequence", "regrouped-sets", "pinfu-beats-wait-fu")


@dataclass(frozen=True)
class TagSettings:
    """The thresholds of the tags that can be tuned."""

    high_fu: int = 50  # the fewest fu after rounding a hand with high-fu has (it also has 4 han or fewer)


def _kuisagari(hand: dict, settings: TagSettings) -> bool:
    """The hand is open and has a yaku worth 1 han less because it is open."""
    plain = hand["plainValues"]
    return plain["open"] and not YAKU_LOSING_A_HAN_WHEN_OPEN.isdisjoint(plain["yaku"])


def _wraparound_dora(hand: dict, settings: TagSettings) -> bool:
    """A dora indicator wraps round and the hand holds that dora. Kan dora indicators count; ura dora indicators don't."""
    tiles = hand["tiles"]
    held = set(kinds(tiles["concealed"] + "".join(call["tiles"] for call in tiles["calls"])))
    return any(WRAPAROUND_DORA.get(indicator) in held for indicator in kinds(tiles["doraIndicators"]))


def _ambiguous_wait(hand: dict, settings: TagSettings) -> bool:
    """The hand's tiles split into sets and a pair in more than one way, and the split chosen changes
    the fu. Only splits that have a yaku count: a split without one can't win. Tenhou scores the split
    worth the most points."""
    return len({split["fu"] for split in hand["splits"] or []}) > 1


def _kind_of_fork(hand: dict) -> str | None:
    """The kind of fork an ambiguous-wait hand holds, or None for a hand that has none or whose fork costs
    nothing. Of a hand's splits, the dearest are the ones worth the most points, the cheaper the ones worth
    less; Tenhou scores a dearest one. The first of these that fits is the kind:

    - None: the hand has no ambiguous-wait, or every split is worth the same points, so the fork changes
      nothing.
    - pinfu-beats-wait-fu: the hand scores pinfu, so the splits with more fu, a wait that gives fu, are
      worth less: the pinfu is worth more than its extra fu.
    - regrouped-sets: a cheaper split has sets that no dearest split has, so the tiles were regrouped.
    - triplet-or-sequence: a split's winning tile completed a triplet, so the hand reads as a triplet or
      a sequence won on the same tile.
    - hidden-wait-fu: the splits hold the same sets and differ only in the wait, which gives fu.
    """
    if not _ambiguous_wait(hand, TagSettings()):
        return None
    splits = hand["splits"]
    dearest = max(split["points"] for split in splits)
    cheaper = [split for split in splits if split["points"] < dearest]
    if not cheaper:
        return None
    if "pinfu" in hand["plainValues"]["yaku"]:
        return "pinfu-beats-wait-fu"
    sets_of_a_dearest_split = {tuple(split["sets"]) for split in splits if split["points"] == dearest}
    if any(tuple(split["sets"]) not in sets_of_a_dearest_split for split in cheaper):
        return "regrouped-sets"
    if any(_is_triplet(split["completed"]) for split in splits):
        return "triplet-or-sequence"
    return "hidden-wait-fu"


def _is_triplet(completed: str) -> bool:
    """A set in mpsz, such as `888m`, is a triplet of three of one tile."""
    return len(completed) == 4 and completed[0] == completed[1] == completed[2]


def _has_kind_of_fork(kind: str):
    def has_kind(hand: dict, settings: TagSettings) -> bool:
        return _kind_of_fork(hand) == kind

    return has_kind


def _open_pinfu_shape(hand: dict, settings: TagSettings) -> bool:
    """The hand is open and its raw fu are 20, which Tenhou scores as 30 fu."""
    plain = hand["plainValues"]
    return plain["open"] and plain["rawFu"] == 20


def _fu_mangan(hand: dict, settings: TagSettings) -> bool:
    """The hand reaches mangan at 3 or 4 han because of its fu: 3 han with 70 fu or more, or 4 han with 40 or more."""
    plain = hand["plainValues"]
    return (plain["han"] == 3 and plain["fu"] >= 70) or (plain["han"] == 4 and plain["fu"] >= 40)


def _high_fu(hand: dict, settings: TagSettings) -> bool:
    """The hand's fu after rounding reach the high-fu threshold, and it has 4 han or fewer, so the fu still
    decide its points."""
    plain = hand["plainValues"]
    return plain["fu"] >= settings.high_fu and plain["han"] <= HIGH_FU_MOST_HAN


def _knife_edge_fu(hand: dict, settings: TagSettings) -> bool:
    """Re-scoring the hand with raw fu 2 higher or 2 lower changes its points. Hands with fixed fu,
    chiitoitsu and pinfu (20 fu by tsumo, 30 by ron), never have it, nor does a hand with no raw fu."""
    plain = hand["plainValues"]
    if plain["rawFu"] is None or not FIXED_FU_YAKU.isdisjoint(plain["yaku"]):
        return False

    def scored(fu: int) -> int:
        return points(han=plain["han"], fu=fu, dealer=plain["dealer"], tsumo=plain["tsumo"])

    return any(scored(_rounded_fu(plain["rawFu"] + step, open_hand=plain["open"])) != scored(plain["fu"])
               for step in (-2, 2))


def _rounded_fu(raw_fu: int, *, open_hand: bool) -> int:
    """Raw fu rounded up to the next 10. An open hand scores at least 30 fu: Tenhou scores the 20 raw fu
    of the open pinfu shape as 30."""
    fu = -(-raw_fu // 10) * 10
    return max(fu, 30) if open_hand else fu


# Every tag, by key, in the order a hand lists them.
TAGS = {
    "kuisagari": _kuisagari,
    "wraparound-dora": _wraparound_dora,
    "ambiguous-wait": _ambiguous_wait,
    **{kind: _has_kind_of_fork(kind) for kind in KINDS_OF_FORK},
    "open-pinfu-shape": _open_pinfu_shape,
    "fu-mangan": _fu_mangan,
    "high-fu": _high_fu,
    "knife-edge-fu": _knife_edge_fu,
}


# Tags that give the answer away when a player knows a hand has them: open-pinfu-shape gives the fu,
# fu-mangan the points. A drill never takes only hands with one of them; it mixes in lookalikes.
TAGS_GIVING_THE_ANSWER_AWAY = frozenset({"open-pinfu-shape", "fu-mangan"})


def hand_tags(hand: dict, settings: TagSettings = TagSettings()) -> list[str]:
    """The keys of the tags the hand record has."""
    return [key for key, has_tag in TAGS.items() if has_tag(hand, settings)]
