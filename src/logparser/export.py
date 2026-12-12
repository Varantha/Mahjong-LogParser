"""Stage 2: export builds the trainer bundle from the hand store.

Only verified hands are exported. The drill engine builds each drill in the
drill catalogue by searching the whole hand store (see docs/adr/0001); the
bundle then stores every hand once, split into chunk files, with a manifest
saying which hands belong to which drill. Export reads only local files: it
never uses the network.

The hands lie in the order of the first drill that holds them, as the catalogue
lists its drills, so a drill's hands fill few chunks and the first drill's fill
the first ones. The manifest names each drill's chunks, so the trainer can deal
a drill's first hand before every chunk has arrived.

The trainer leaves out double riichi, haitei, houtei, rinshan, chankan, tenhou
and chiihou, so a hand won in one of those situations never reaches the bundle,
and the bundle's situation doesn't have them. It also never serves the second
winner of a double ron, whose honba and riichi sticks are not its own, or a double
yakuman, which it does not score. Those hands stay in the hand store and reach no
drill. Each call reaches the bundle as its call string alone.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from logparser.build import generator, timestamp
from logparser.counts import HandCounts
from logparser.drills import DrawnDrill, Drill, draw_drills
from logparser.hand_store import HandStore
from logparser.yaku import YAKUMAN_HAN

SCHEMA_VERSION = "2.2.0"
SCHEMA_PATH = Path(__file__).parent / "schema" / "trainer-bundle.schema.json"
DEFAULT_CHUNK_SIZE = 200
# The parts of a hand-store record the trainer sees. Replay links, quarantine
# reasons and anything else stay in the hand store.
BUNDLE_FIELDS = ("id", "situation", "tiles", "answerKey", "plainValues", "tags")
# The parts of a situation the trainer leaves out. A hand with one of them set stays in the hand store.
LEFT_OUT_SITUATIONS = frozenset({"doubleRiichi", "lastTile", "rinshan", "chankan", "firstDraw"})


class HandStoreOutOfDate(Exception):
    """The hand store holds a hand from before calls had call strings."""


@dataclass(frozen=True)
class ExportSummary:
    manifest: dict
    drills: list[DrawnDrill]

    @property
    def drills_with_a_short_part(self) -> list[DrawnDrill]:
        """The drills with a part that every year of logs in the hand store together could not fill. Such a
        drill is made up from its other parts, and is short only when the whole pool is."""
        return [drill for drill in self.drills if drill.shortfalls]


def export_bundle(hands: HandStore, folder: Path, catalogue: list[Drill], *,
                  chunk_size: int = DEFAULT_CHUNK_SIZE, seed: int = 0,
                  built_at: datetime | None = None) -> ExportSummary:
    """Writes the trainer bundle to `folder`, replacing any earlier bundle there. Returns its manifest and
    each drill as drawn, so the caller can say which drills fall short. Raises HandStoreOutOfDate, writing
    nothing, when a hand it would export has a call without a call string."""
    drawn = draw_drills(catalogue, (hand for hand in hands.verified_hands() if not _left_out(hand)), seed=seed)
    # Each hand once, in the order of the first drill that holds it.
    hand_ids = list(dict.fromkeys(hand_id for drill in drawn for hand_id in drill.hand_ids))
    bundle_hands = [_bundle_hand(hands.get(hand_id)) for hand_id in hand_ids]
    chunks = {
        f"hands-{number:03d}.json": {"schemaVersion": SCHEMA_VERSION, "hands": bundle_hands[start:start + chunk_size]}
        for number, start in enumerate(range(0, len(bundle_hands), chunk_size))
    }
    chunk_of = {hand["id"]: name for name, chunk in chunks.items() for hand in chunk["hands"]}
    drills = [{"key": drill.key, "handIds": drill.hand_ids,
               "chunks": sorted({chunk_of[hand_id] for hand_id in drill.hand_ids})} for drill in drawn]
    counts = HandCounts(bundle_hands)
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "build": {
            "builtAt": timestamp(built_at or datetime.now(timezone.utc)),
            "generator": generator(),
            "seed": seed,
        },
        "counts": {
            "hands": len(bundle_hands),
            "drills": {drill["key"]: len(drill["handIds"]) for drill in drills},
            "tags": counts.tags(),
            "limitTiers": counts.limit_tiers(),
        },
        "chunks": list(chunks),
        "drills": drills,
    }

    validator = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    for document in [manifest, *chunks.values()]:
        validator.validate(document)
    _write(Path(folder), manifest, chunks)
    return ExportSummary(manifest, drawn)


def _left_out(record: dict) -> bool:
    """Whether the trainer never serves the hand: it was won in a situation the trainer leaves out, it is the
    second winner of a double ron, or it is a double yakuman (a yakuman of more han than one)."""
    situation, answer_key = record["situation"], record["answerKey"]
    double_yakuman = answer_key["limitTier"] == "yakuman" and answer_key["han"] > YAKUMAN_HAN
    return situation["secondWinner"] or double_yakuman or any(situation[name] for name in LEFT_OUT_SITUATIONS)


def _bundle_hand(record: dict) -> dict:
    hand = {field: record[field] for field in BUNDLE_FIELDS}
    hand["situation"] = {key: value for key, value in record["situation"].items() if key not in LEFT_OUT_SITUATIONS}
    try:
        hand["tiles"] = {**record["tiles"], "calls": [call["string"] for call in record["tiles"]["calls"]]}
    except KeyError:
        raise HandStoreOutOfDate(f"hand {record['id']} was ingested before calls had call strings") from None
    return hand


def _write(folder: Path, manifest: dict, chunks: dict[str, dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for stale in [*folder.glob("hands-*.json"), folder / "manifest.json"]:
        stale.unlink(missing_ok=True)
    for name, chunk in chunks.items():
        (folder / name).write_text(json.dumps(chunk, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
