"""The drill engine: each drill in the drill catalogue is drawn from the whole hand store.

These tests give the engine hands built by hand: just an ID, plain values and tags, the parts
of a hand a drill filters on.
"""

from collections import Counter

import pytest

from logparser.drills import CatalogueError, Shortfall, draw_drills, load_catalogue


def hand(number: int, *, year: int = 2024, tags: tuple[str, ...] = (), **plain_values) -> dict:
    """A verified hand: by default a closed 1 han 30 fu ron with riichi, from a log of `year`."""
    return {
        "id": f"{year}010112gm-00a9-0000-{number:08x}/0/0",
        "plainValues": {
            "han": 1, "fu": 30, "rawFu": 30, "limitTier": "none", "dealer": False, "tsumo": False, "open": False,
            "yaku": ["riichi"], "doraCount": 0, "honba": 0, "riichiSticks": 0, "callTypes": [],
            **plain_values,
        },
        "tags": list(tags),
    }


def catalogue(tmp_path, toml: str):
    path = tmp_path / "drills.toml"
    path.write_text(toml)
    return load_catalogue(path)


def drawn_ids(drill) -> set[str]:
    return set(drill.hand_ids)


def ids(hands: list[dict]) -> set[str]:
    return {hand["id"] for hand in hands}


def test_a_drill_takes_only_hands_from_its_pool(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "payments"
        target = 500
        pool = { tsumo = true }
    """)
    tsumo, ron = hand(1, tsumo=True), hand(2)

    [payments] = draw_drills(drills, [tsumo, ron])

    assert (payments.key, drawn_ids(payments)) == ("payments", {tsumo["id"]})


def test_a_condition_with_several_values_takes_hands_with_any_of_them(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "big-hands"
        target = 500
        pool = { limitTier = ["haneman", "sanbaiman"] }
    """)
    haneman, baiman, sanbaiman = hand(1, limitTier="haneman"), hand(2, limitTier="baiman"), hand(3, limitTier="sanbaiman")

    [big_hands] = draw_drills(drills, [haneman, baiman, sanbaiman])

    assert drawn_ids(big_hands) == {haneman["id"], sanbaiman["id"]}


def test_a_condition_on_yaku_call_types_or_tags_takes_hands_holding_any_of_its_values(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "rare-situations"
        target = 500
        pool = { yaku = ["haitei", "rinshan"] }

        [[drill]]
        key = "chi-hands"
        target = 500
        pool = { callTypes = "chi" }

        [[drill]]
        key = "kuisagari-hands"
        target = 500
        pool = { tags = "kuisagari" }
    """)
    haitei = hand(1, yaku=["menzen-tsumo", "haitei"], tsumo=True)
    rinshan = hand(2, yaku=["rinshan", "dora"], tsumo=True)
    chi_kuisagari = hand(3, yaku=["ittsu"], open=True, callTypes=["pon", "chi"], tags=["kuisagari"])
    riichi = hand(4)

    rare, chi, kuisagari = draw_drills(drills, [haitei, rinshan, chi_kuisagari, riichi])

    assert (drawn_ids(rare), drawn_ids(chi), drawn_ids(kuisagari)) == (
        {haitei["id"], rinshan["id"]}, {chi_kuisagari["id"]}, {chi_kuisagari["id"]})


def test_a_drill_with_no_pool_draws_its_target_of_hands_at_random_from_every_hand_repeatably_by_seed(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "everything"
        target = 3
    """)
    hands = [hand(number) for number in range(10)]

    [first], [same_seed], [other_seed] = (draw_drills(drills, hands, seed=seed) for seed in (1, 1, 2))

    assert len(first.hand_ids) == 3 and drawn_ids(first) <= {hand["id"] for hand in hands}
    assert (first.hand_ids == same_seed.hand_ids, first.hand_ids == other_seed.hand_ids) == (True, False)


def test_a_drill_draws_from_the_logs_of_every_year_at_once_not_the_newest_first(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "everything"
        target = 400
    """)
    in_2024 = [hand(number, year=2024) for number in range(500)]
    in_2023 = [hand(number, year=2023) for number in range(500)]

    [everything] = draw_drills(drills, in_2023 + in_2024)

    drawn = drawn_ids(everything)
    assert (len(drawn), len(drawn & ids(in_2024)) > 100, len(drawn & ids(in_2023)) > 100) == (400, True, True)


def test_a_drill_the_hand_store_cannot_fill_takes_every_pool_hand_and_says_how_short_it_falls(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "payments"
        target = 5
        pool = { tsumo = true }
    """)
    tsumo = [hand(1, year=2024, tsumo=True), hand(2, year=2023, tsumo=True), hand(3, year=2019, tsumo=True)]
    ron = [hand(number, year=2024) for number in range(4, 10)]

    [payments] = draw_drills(drills, tsumo + ron)

    assert (drawn_ids(payments), payments.target, payments.short_by) == (ids(tsumo), 5, 2)


def test_a_drill_the_hand_store_can_fill_falls_short_by_nothing(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "everything"
        target = 2
    """)

    [everything] = draw_drills(drills, [hand(number) for number in range(3)])

    assert everything.short_by == 0


BIG_HANDS = """
    [[drill]]
    key = "big-hands"
    target = 4
    pool = { limitTier = ["haneman", "sanbaiman"] }
    quotas = [{ share = 0.5, where = { limitTier = "sanbaiman" } }]
"""


def test_a_quota_gives_its_share_of_a_drill_to_pool_hands_that_are_rarer_in_real_games(tmp_path):
    haneman = [hand(number, han=6, limitTier="haneman") for number in range(40)]
    sanbaiman = [hand(number, han=11, limitTier="sanbaiman") for number in range(40, 42)]
    mangan = [hand(number, han=5, limitTier="mangan") for number in range(42, 50)]

    [big_hands] = draw_drills(catalogue(tmp_path, BIG_HANDS), haneman + sanbaiman + mangan)

    assert (len(big_hands.hand_ids), drawn_ids(big_hands) >= ids(sanbaiman)) == (4, True)
    assert drawn_ids(big_hands) <= ids(haneman + sanbaiman)


def test_a_quota_draws_from_the_logs_of_every_year_at_once(tmp_path):
    sanbaiman_2024 = [hand(number, year=2024, han=11, limitTier="sanbaiman") for number in range(100)]
    sanbaiman_2023 = [hand(number, year=2023, han=11, limitTier="sanbaiman") for number in range(100)]
    haneman = [hand(number, han=6, limitTier="haneman") for number in range(200, 300)]
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "big-hands"
        target = 100
        pool = { limitTier = ["haneman", "sanbaiman"] }
        quotas = [{ share = 0.8, where = { limitTier = "sanbaiman" } }]
    """)

    [big_hands] = draw_drills(drills, sanbaiman_2024 + sanbaiman_2023 + haneman)

    drawn = drawn_ids(big_hands)
    assert (len(drawn & ids(sanbaiman_2024)) > 10, len(drawn & ids(sanbaiman_2023)) > 10) == (True, True)
    assert len(drawn & ids(sanbaiman_2024 + sanbaiman_2023)) >= 80


def test_a_quota_the_hand_store_cannot_fill_is_made_up_from_the_rest_of_the_pool(tmp_path):
    haneman = [hand(number, han=6, limitTier="haneman") for number in range(10)]
    sanbaiman = hand(10, han=11, limitTier="sanbaiman")

    [big_hands] = draw_drills(catalogue(tmp_path, BIG_HANDS), [*haneman, sanbaiman])

    assert (len(big_hands.hand_ids), big_hands.short_by, sanbaiman["id"] in big_hands.hand_ids) == (4, 0, True)
    assert big_hands.shortfalls == [Shortfall(part="limitTier = sanbaiman", wanted=2, found=1)]


YAKUMAN_EXTRAS = """
    [[drill]]
    key = "big-hands"
    target = 4
    pool = { han = [6, 13] }
    yakuman = [
      { count = 2, where = { yaku = "daisangen" } },
      { count = 1, where = { yaku = "kokushi-musou" } },
    ]
"""


def yakuman_hand(number: int, yaku: str, **plain_values) -> dict:
    return hand(number, han=13, limitTier="yakuman", yaku=[yaku], **plain_values)


def test_a_drill_draws_its_yakuman_extras_on_top_of_its_target_and_its_base_never_takes_a_yakuman(tmp_path):
    haneman = [hand(number, han=6, limitTier="haneman") for number in range(10)]
    daisangen = [yakuman_hand(number, "daisangen") for number in range(10, 15)]
    kokushi = [yakuman_hand(number, "kokushi-musou") for number in range(15, 20)]
    suuankou = [yakuman_hand(number, "suuankou") for number in range(20, 25)]
    # Han 13 is in the pool, and a yakuman hand has it, but the base still never takes one.
    kazoe = [hand(number, han=13, limitTier="kazoe-yakuman") for number in range(25, 27)]

    [big_hands] = draw_drills(catalogue(tmp_path, YAKUMAN_EXTRAS), haneman + daisangen + kokushi + suuankou + kazoe)

    assert (len(big_hands.base_ids), len(big_hands.yakuman_ids), big_hands.short_by) == (4, 3, 0)
    assert big_hands.hand_ids == big_hands.base_ids + big_hands.yakuman_ids
    assert set(big_hands.base_ids) <= ids(haneman + kazoe)
    assert len(set(big_hands.yakuman_ids) & ids(daisangen)) == 2 and len(set(big_hands.yakuman_ids) & ids(kokushi)) == 1


def test_a_yakuman_extra_the_hand_store_cannot_fill_says_so_and_is_not_made_up_from_the_base(tmp_path):
    haneman = [hand(number, han=6, limitTier="haneman") for number in range(10)]
    daisangen = [yakuman_hand(10, "daisangen")]

    [big_hands] = draw_drills(catalogue(tmp_path, YAKUMAN_EXTRAS), haneman + daisangen)

    assert (len(big_hands.base_ids), big_hands.yakuman_ids, big_hands.short_by) == (4, [daisangen[0]["id"]], 0)
    assert big_hands.shortfalls == [Shortfall(part="yaku = daisangen", wanted=2, found=1, extra=True),
                                    Shortfall(part="yaku = kokushi-musou", wanted=1, found=0, extra=True)]


def test_the_pool_does_not_apply_to_yakuman_extras(tmp_path):
    [drill] = catalogue(tmp_path, """
        [[drill]]
        key = "payments"
        target = 2
        pool = { tsumo = true }
        yakuman = [{ count = 1, where = { tsumo = false } }]
    """)
    tsumo = [hand(number, tsumo=True) for number in range(3)]
    ron_yakuman = yakuman_hand(3, "daisangen")

    [payments] = draw_drills([drill], [*tsumo, ron_yakuman])

    assert payments.yakuman_ids == [ron_yakuman["id"]]


def test_a_condition_on_kuisagari_changing_the_points_takes_hands_whose_open_or_closed_value_changes_what_they_pay(tmp_path):
    [drill] = catalogue(tmp_path, """
        [[drill]]
        key = "open-hand-han"
        target = 500
        pool = { kuisagariChangesPoints = true }
    """)
    # 2 han 30 fu open pays 2000, and 3 han closed 3900.
    open_honitsu = hand(1, han=2, fu=30, open=True, yaku=["honitsu"], callTypes=["pon"])
    # 4 han 40 fu is mangan, and so is 5 han: the open or closed value makes no difference to what it pays.
    open_mangan = hand(2, han=4, fu=40, limitTier="mangan", open=True, yaku=["honitsu"], callTypes=["pon"])
    # 6 han closed is haneman, and open 5 han mangan.
    closed_chinitsu = hand(3, han=6, fu=30, limitTier="haneman", yaku=["riichi", "chinitsu"])
    # Two such yaku lose 2 han: the closed 4 han 30 fu pays 7700 and open at 2 han only 2000.
    closed_two = hand(4, han=4, fu=30, yaku=["riichi", "honitsu", "chanta"])
    # No such yaku at all.
    tanyao = hand(5, han=2, fu=30, yaku=["riichi", "tanyao"])

    [open_hand_han] = draw_drills([drill], [open_honitsu, open_mangan, closed_chinitsu, closed_two, tanyao])

    assert drawn_ids(open_hand_han) == ids([open_honitsu, closed_chinitsu, closed_two])


SPLIT = """
    [[drill]]
    key = "ron-payments"
    target = 10
    pool = { tsumo = false }
    quotas = [
      { share = 0.5, where = { han = 1 } },
      { share = 0.5, where = { han = 2 } },
    ]
    split = { share = 0.4, where = { dealer = true } }
    yakuman = [{ count = 5, where = { yaku = "daisangen" } }]
"""


def test_a_split_gives_its_share_of_every_part_of_a_drill_to_the_hands_that_meet_its_conditions(tmp_path):
    one_han = [hand(number, dealer=number % 2 == 0) for number in range(100)]
    two_han = [hand(number, han=2, dealer=number % 2 == 0) for number in range(100, 200)]
    three_han = [hand(number, han=3, dealer=number % 2 == 0) for number in range(200, 300)]
    daisangen = [yakuman_hand(number, "daisangen", dealer=number % 2 == 0) for number in range(300, 330)]

    [ron_payments] = draw_drills(catalogue(tmp_path, SPLIT), one_han + two_han + three_han + daisangen)

    drawn = [hand for hand in one_han + two_han + three_han + daisangen if hand["id"] in drawn_ids(ron_payments)]
    cells = {(han, dealer): sum(1 for hand in drawn if hand["plainValues"]["han"] == han
                                and hand["plainValues"]["dealer"] == dealer and hand["plainValues"]["limitTier"] == "none")
             for han in (1, 2, 3) for dealer in (True, False)}
    assert cells == {(1, True): 2, (1, False): 3, (2, True): 2, (2, False): 3, (3, True): 0, (3, False): 0}
    assert (len(ron_payments.base_ids), len(ron_payments.yakuman_ids)) == (10, 5)
    assert sum(1 for hand in daisangen if hand["id"] in ron_payments.yakuman_ids and hand["plainValues"]["dealer"]) == 2


def test_a_part_a_split_leaves_short_says_which_side_of_the_split_ran_out_and_the_rest_of_the_drill_makes_it_up(tmp_path):
    dealer_one_han = [hand(number, dealer=True) for number in range(2)]
    non_dealer_one_han = [hand(number, dealer=False) for number in range(10, 60)]

    [ron_payments] = draw_drills(catalogue(tmp_path, SPLIT), dealer_one_han + non_dealer_one_han)

    assert len(ron_payments.base_ids) == 10 and ron_payments.short_by == 0
    assert Shortfall(part="han = 1, dealer = True", wanted=2, found=2) not in ron_payments.shortfalls
    assert Shortfall(part="han = 2, dealer = True", wanted=2, found=0) in ron_payments.shortfalls


@pytest.mark.parametrize("target, shares, counts", [
    (1000, [0.145, 0.285, 0.375, 0.025, 0.07, 0.1], [145, 285, 375, 25, 70, 100]),
    (850, [0.2, 0.1, 0.06, 0.64], [170, 85, 51, 544]),
])
def test_a_share_is_that_many_hands_of_the_target_whatever_floats_do(tmp_path, target, shares, counts):
    quotas = ", ".join(f"{{ share = {share}, where = {{ han = {han} }} }}" for han, share in enumerate(shares, start=1))
    [drill] = catalogue(tmp_path, f'[[drill]]\nkey = "cells"\ntarget = {target}\nquotas = [{quotas}]\n')
    hands = [hand(han * 10000 + number, han=han) for han in range(1, 7) for number in range(2000)]

    [cells] = draw_drills([drill], hands)

    drawn = [hand for hand in hands if hand["id"] in drawn_ids(cells)]
    assert [sum(1 for hand in drawn if hand["plainValues"]["han"] == han) for han in range(1, 7)] == counts + [0] * (6 - len(counts))


def test_a_quota_can_name_a_count_of_hands_in_place_of_a_share(tmp_path):
    [drill] = catalogue(tmp_path, """
        [[drill]]
        key = "big-hands"
        target = 850
        quotas = [
          { count = 190, where = { han = 6 } },
          { count = 145, where = { han = 7 } },
          { share = 0.1, where = { han = 8 } },
        ]
    """)
    hands = [hand(han * 1000 + number, han=han) for han in (6, 7, 8, 9) for number in range(800)]

    [big_hands] = draw_drills([drill], hands)

    drawn = [hand for hand in hands if hand["id"] in drawn_ids(big_hands)]
    counts = {han: sum(1 for hand in drawn if hand["plainValues"]["han"] == han) for han in (6, 7, 8, 9)}
    assert (counts[6] >= 190, counts[7] >= 145, counts[8] >= 85, sum(counts.values())) == (True, True, True, 850)
    assert [part.wanted for part in drill.parts()] == [190, 145, 85, 430]


def test_quotas_that_add_up_to_exactly_the_whole_drill_are_accepted_however_the_floats_add_up(tmp_path):
    shares = [0.08, 0.04, 0.04, 0.09, 0.05, 0.05, 0.09, 0.05, 0.05, 0.09, 0.025, 0.025, 0.02, 0.02, 0.02, 0.03, 0.01,
              0.20, 0.02]
    quotas = ", ".join(f"{{ share = {share}, where = {{ honba = {number} }} }}" for number, share in enumerate(shares))

    [drill] = catalogue(tmp_path, f'[[drill]]\nkey = "cells"\ntarget = 1000\nquotas = [{quotas}]\n')

    assert [part.wanted for part in drill.parts()] == [80, 40, 40, 90, 50, 50, 90, 50, 50, 90, 25, 25, 20, 20, 20, 30, 10,
                                                      200, 20, 0]


@pytest.mark.parametrize("entry, problem", [
    ('pool = { limittier = "yakuman" }', "limittier"),
    ('quotas = [{ share = 0.5, where = { dealr = true } }]', "dealr"),
    ('pool = { tags = "no-such-tag" }', "no-such-tag"),
    ('quotas = [{ share = 0.5, were = { dealer = true } }]', "were"),
    ('quotas = [{ share = 0.5, count = 5, where = { dealer = true } }]', "share or a count"),
    ('quotas = [{ where = { dealer = true } }]', "share or a count"),
    ('quotas = [{ count = 501, where = { dealer = true } }, { count = 0, where = { honba = 1 } }]', "quotas"),
    ('quotas = [{ share = 0.6, where = { dealer = true } }, { share = 0.6, where = { honba = 1 } }]', "quotas"),
    ('pool = { limitTier = ["haneman", "yakuman"] }', "yakuman hands only as its yakuman extras"),
    ('quotas = [{ share = 0.5, where = { limitTier = "yakuman" } }]', "yakuman hands only as its yakuman extras"),
    ('split = { share = 1.5, where = { dealer = true } }', "split"),
    ('split = { share = 0.5, were = { dealer = true } }', "were"),
    ('split = { share = 0.5, where = { dealr = true } }', "dealr"),
    ('yakuman = [{ count = 2, were = { tsumo = true } }]', "were"),
    ('yakuman = [{ count = 2, where = { yaku = "daisangen" }, share = 0.1 }]', "share"),
    ('yakuman = [{ count = -1, where = {} }]', "count"),
])
def test_a_drill_the_engine_cannot_follow_is_refused_naming_the_drill_and_the_problem(tmp_path, entry, problem):
    with pytest.raises(CatalogueError, match=f"'payments'.*{problem}"):
        catalogue(tmp_path, f'[[drill]]\nkey = "payments"\ntarget = 500\n{entry}\n')


def test_a_tag_that_names_the_answer_of_a_hand_is_an_ordinary_condition(tmp_path):
    drills = catalogue(tmp_path, """
        [[drill]]
        key = "open-hand-fu"
        target = 500
        pool = { tags = ["open-pinfu-shape", "fu-mangan"] }
    """)
    open_pinfu, other = hand(1, open=True, tags=["open-pinfu-shape"]), hand(2)

    [open_hand_fu] = draw_drills(drills, [open_pinfu, other])

    assert drawn_ids(open_hand_fu) == {open_pinfu["id"]}


def test_a_catalogue_with_two_drills_under_one_key_is_refused(tmp_path):
    with pytest.raises(CatalogueError, match="'payments'"):
        catalogue(tmp_path, '[[drill]]\nkey = "payments"\ntarget = 500\n\n[[drill]]\nkey = "payments"\ntarget = 50\n')


# The drill catalogue this repo ships. Each test gives a drill hands of every kind of its mix, more than it
# could want, and checks which of them it ends up with.

def shipped_drill(key: str, hands: list[dict]):
    [drill] = [drill for drill in draw_drills(load_catalogue(), hands) if drill.key == key]
    return drill


class Supply:
    """Hands to draw from, each with an ID of its own."""

    def __init__(self):
        self.hands = []

    def of(self, count: int, **values) -> list[dict]:
        made = [hand(len(self.hands) + number, **values) for number in range(count)]
        self.hands += made
        return made


def tally(drill, supply: Supply, *facts) -> Counter:
    """How many of the drill's base hands have each combination of the plain values `facts`, by name."""
    drawn = [hand for hand in supply.hands if hand["id"] in drill.base_ids]
    return Counter(tuple(hand["plainValues"][fact] for fact in facts) for hand in drawn)


def test_the_catalogue_holds_every_drill_in_the_drill_table_balanced_second():
    assert [(drill.key, drill.target) for drill in load_catalogue()] == [
        ("everything", 1000), ("balanced", 1000), ("fu-rounding-edge", 1000), ("tricky-waits", 1000),
        ("high-fu", 1000), ("open-hand-fu", 1000), ("mangan-or-not", 1000), ("open-hand-han", 1000),
        ("big-hands", 850), ("tsumo-payments", 1000), ("ron-payments", 1000)]


def test_every_drills_quotas_and_the_rest_add_up_to_its_target_in_whole_hands():
    for drill in load_catalogue():
        assert sum(part.wanted for part in drill.parts()) == drill.target, drill.key


def test_a_drill_with_no_yakuman_extras_never_holds_a_yakuman_hand():
    supply = Supply()
    supply.of(2000)
    supply.of(2000, han=13, limitTier="yakuman", yaku=["suuankou"])

    drawn = [drill for drill in draw_drills(load_catalogue(), supply.hands) if drill.key in (
        "fu-rounding-edge", "tricky-waits", "high-fu", "open-hand-fu", "mangan-or-not", "open-hand-han")]

    assert [drill.hand_ids for drill in drawn if drawn_ids(drill) & ids(supply.hands[2000:])] == []


@pytest.mark.parametrize("key, tag", [
    ("fu-rounding-edge", "knife-edge-fu"),
    ("tricky-waits", "hidden-wait-fu"),
])
def test_a_drill_on_a_tag_takes_only_hands_with_one_of_its_tags(key, tag):
    supply = Supply()
    tagged = supply.of(600, tags=[tag], rawFu=30, open=True, han=2) + supply.of(600, tags=[tag], rawFu=32, open=True, han=3)
    supply.of(800)
    supply.of(800, tags=["kuisagari"], open=True)

    drill = shipped_drill(key, supply.hands)

    assert drawn_ids(drill) <= ids(tagged)


def test_everything_has_floors_for_the_rare_hands_and_a_yakuman_of_three_kinds_on_top():
    supply = Supply()
    supply.of(3000)
    rare = (supply.of(2, han=9, limitTier="baiman") + supply.of(2, han=10, limitTier="baiman")
            + supply.of(2, han=11, limitTier="sanbaiman") + supply.of(1, han=13, limitTier="kazoe-yakuman")
            + supply.of(3, fu=60) + supply.of(2, fu=70) + supply.of(1, fu=80))
    yakuman = {key: supply.of(5, han=13, limitTier="yakuman", yaku=[key])
               for key in ("suuankou", "kokushi-musou", "daisangen", "tsuuiisou")}

    everything = shipped_drill("everything", supply.hands)

    assert drawn_ids(everything) >= ids(rare)
    assert (len(everything.base_ids), everything.short_by, len(everything.yakuman_ids)) == (1000, 0, 3)
    assert [len(drawn_ids(everything) & ids(yakuman[key])) for key in yakuman] == [1, 1, 1, 0]
    assert everything.hand_ids == everything.base_ids + everything.yakuman_ids


def test_balanced_takes_the_same_number_of_hands_for_each_han_and_fu_cell_and_each_han_from_5_to_12():
    supply = Supply()
    cells = {1: [30, 40, 50, 60, 70], 2: [20, 25, 30, 40, 50, 60, 70], 3: [20, 25, 30, 40, 50, 60, 70],
             4: [20, 25, 30, 40, 50, 60, 70]}
    for han, fus in cells.items():
        for fu in fus:
            supply.of(60, han=han, fu=fu)
    supply.of(60, han=2, fu=80)
    supply.of(60, han=4, fu=100)
    for han, tier in [(5, "mangan"), (6, "haneman"), (7, "haneman"), (8, "baiman"), (9, "baiman"), (10, "baiman"),
                      (11, "sanbaiman"), (12, "sanbaiman")]:
        supply.of(60, han=han, limitTier=tier)
    supply.of(40, han=13, limitTier="kazoe-yakuman")
    keys = ["suuankou", "kokushi-musou", "daisangen", "shousuushii", "suuankou-tanki", "tsuuiisou", "chinroutou",
            "ryuuiisou", "chuuren-poutou", "kokushi-musou-13-wait", "daisuushii"]
    for key in keys:
        supply.of(3, han=13, limitTier="yakuman", yaku=[key])

    balanced = shipped_drill("balanced", supply.hands)

    counts = tally(balanced, supply, "han", "fu")
    assert all(counts[(han, fu)] == 28 for han, fus in cells.items() for fu in fus)
    assert counts[(2, 80)] + counts[(4, 100)] == 22
    assert [sum(n for (han, _), n in counts.items() if han == level) for level in range(5, 13)] == [28] * 8
    assert (counts[(13, 30)], len(balanced.base_ids), len(balanced.yakuman_ids)) == (26, 1000, 11)
    drawn_yaku = Counter(tuple(hand["plainValues"]["yaku"]) for hand in supply.hands if hand["id"] in balanced.yakuman_ids)
    assert drawn_yaku == {(key,): 1 for key in keys}


def test_balanced_takes_every_hand_of_a_cell_that_has_fewer_than_the_equal_share_and_says_so():
    supply = Supply()
    supply.of(500, han=1, fu=30)
    supply.of(10, han=1, fu=40)

    balanced = shipped_drill("balanced", supply.hands)

    assert tally(balanced, supply, "han", "fu")[(1, 40)] == 10
    assert Shortfall(part="han = 1, fu = 40", wanted=28, found=10) in balanced.shortfalls


def test_fu_rounding_edge_takes_hands_by_raw_fu_and_by_how_they_were_won():
    supply = Supply()
    knife = ["knife-edge-fu"]
    for raw, open_hand, tsumo in [(30, False, True), (30, True, False), (32, False, False), (32, False, True),
                                  (32, True, False), (40, False, False), (42, True, False), (50, False, False),
                                  (62, True, False)]:
        supply.of(400, tags=knife, rawFu=raw, open=open_hand, tsumo=tsumo, callTypes=["chi"] if open_hand else [])
    supply.of(400, rawFu=32)

    drill = shipped_drill("fu-rounding-edge", supply.hands)

    counts = tally(drill, supply, "rawFu", "open", "tsumo")
    assert {cell: counts[cell] for cell in [(30, False, True), (30, True, False), (32, False, False), (32, False, True),
                                            (32, True, False)]} == {(30, False, True): 100, (30, True, False): 200,
                                                                    (32, False, False): 150, (32, False, True): 100,
                                                                    (32, True, False): 150}
    # Raw fu 40 and 42 share 250 hands between them, and raw fu 50 and more share 50.
    assert (counts[(40, False, False)] + counts[(42, True, False)], counts[(50, False, False)] + counts[(62, True, False)]) == (250, 50)


def test_tricky_waits_takes_hidden_wait_fu_by_han_and_fu_and_each_other_kind_of_fork_as_often_as_the_spec_says():
    supply = Supply()
    hidden = ["ambiguous-wait", "hidden-wait-fu"]
    supply.of(500, tags=hidden, han=2, fu=40)
    supply.of(150, tags=hidden, han=4, fu=40)
    supply.of(60, tags=hidden, han=5, fu=60)
    pinfu = supply.of(500, tags=["ambiguous-wait", "pinfu-beats-wait-fu"])
    triplet = supply.of(500, tags=["ambiguous-wait", "triplet-or-sequence"])
    regrouped = supply.of(500, tags=["ambiguous-wait", "regrouped-sets"])
    no_kind = supply.of(500, tags=["ambiguous-wait"])

    drill = shipped_drill("tricky-waits", supply.hands)

    drawn = drawn_ids(drill)
    counts = tally(drill, supply, "han", "fu")
    assert [len(drawn & ids(kind)) for kind in (pinfu, triplet, regrouped, no_kind)] == [200, 150, 100, 0]
    assert (counts[(5, 60)], counts[(4, 40)], counts[(2, 40)]) == (50, 100, 400)


def test_high_fu_takes_40_fu_hands_only_with_a_kan_and_nothing_with_more_than_3_han():
    supply = Supply()
    kan = supply.of(300, han=2, fu=40, callTypes=["closed-kan"], open=False)
    supply.of(300, han=2, fu=40)
    for fu in (50, 60, 70, 80):
        supply.of(400, han=3, fu=fu)
    supply.of(400, han=4, fu=60)
    supply.of(400, han=1, fu=30)

    drill = shipped_drill("high-fu", supply.hands)

    counts = tally(drill, supply, "han", "fu")
    assert (len(drawn_ids(drill) & ids(kan)), counts[(3, 50)], counts[(3, 60)], counts[(3, 70)], counts[(3, 80)]) == (
        100, 300, 300, 250, 50)
    assert set(tally(drill, supply, "han")) == {(2,), (3,)} and len(drill.base_ids) == 1000


def test_open_hand_fu_takes_open_hands_up_to_4_han_by_raw_fu_and_fu():
    supply = Supply()
    open_hand = dict(open=True, callTypes=["chi"])
    supply.of(500, han=1, rawFu=20, **open_hand)
    supply.of(500, han=2, rawFu=26, **open_hand)
    supply.of(500, han=3, fu=40, rawFu=34, **open_hand)
    supply.of(500, han=4, fu=60, rawFu=52, **open_hand)
    closed_and_big = supply.of(500, han=2, rawFu=20) + supply.of(500, han=5, limitTier="mangan", rawFu=20, **open_hand)

    drill = shipped_drill("open-hand-fu", supply.hands)

    counts = tally(drill, supply, "rawFu")
    assert (counts[(20,)] >= 200, counts[(26,)] >= 250, counts[(34,)] >= 350, counts[(52,)] >= 100) == (True,) * 4
    assert sum(counts.values()) == 1000 and not drawn_ids(drill) & ids(closed_and_big)


def test_mangan_or_not_takes_the_hands_that_need_a_count_by_han_fu_and_how_they_were_won():
    supply = Supply()
    kan = ["closed-kan"]
    cells = {
        "closed ron 4h40": dict(han=4, fu=40, limitTier="mangan"),
        "closed tsumo 4h40": dict(han=4, fu=40, limitTier="mangan", tsumo=True),
        "open 4h40": dict(han=4, fu=40, limitTier="mangan", open=True, callTypes=["pon"]),
        "3h70": dict(han=3, fu=70, limitTier="mangan"),
        "closed tsumo 4h30": dict(han=4, fu=30, tsumo=True),
        "open 4h30": dict(han=4, fu=30, open=True, callTypes=["pon"]),
        "pinfu ron 4h30": dict(han=4, fu=30, yaku=["pinfu", "riichi"]),
        "4h20": dict(han=4, fu=20, tsumo=True),
        "4h25": dict(han=4, fu=25),
        "3h60": dict(han=3, fu=60),
        "3h50 kan": dict(han=3, fu=50, callTypes=kan),
        "3h40 kan": dict(han=3, fu=40, callTypes=kan),
    }
    made = {name: supply.of(400, **values) for name, values in cells.items()}

    drill = shipped_drill("mangan-or-not", supply.hands)

    drawn = drawn_ids(drill)
    wanted = {"closed ron 4h40": 140, "closed tsumo 4h40": 130, "open 4h40": 130, "3h70": 100, "closed tsumo 4h30": 120,
              "open 4h30": 140, "pinfu ron 4h30": 60, "4h20": 40, "4h25": 10, "3h60": 60, "3h50 kan": 40, "3h40 kan": 20}
    found = {name: len(drawn & ids(hands)) for name, hands in made.items()}
    # The last 10 hands are drawn from every hand of 3 or 4 han, so a cell may hold some of them.
    assert all(wanted[name] <= found[name] <= wanted[name] + 10 for name in wanted)
    assert sum(found.values()) == 1000


def test_open_hand_han_takes_each_yaku_open_and_closed_and_only_where_open_or_closed_changes_the_points():
    supply = Supply()
    quotas = {("junchan", True): 60, ("junchan", False): 60, ("chinitsu", True): 50, ("chinitsu", False): 50,
              ("chanta", True): 80, ("chanta", False): 60, ("ittsu", True): 100, ("ittsu", False): 100,
              ("honitsu", True): 120, ("honitsu", False): 80, ("sanshoku-doujun", True): 120,
              ("sanshoku-doujun", False): 120}
    made = {}
    for (yaku, open_hand), _ in quotas.items():
        # Open at 2 han 30 fu pays 2000, closed at 3 han 30 fu 3900: the value changes the points.
        values = dict(yaku=[yaku], han=2, callTypes=["pon"]) if open_hand else dict(yaku=["riichi", yaku], han=3)
        made[yaku, open_hand] = supply.of(300, open=open_hand, **values)
    # The same yaku where mangan is mangan either way, which no longer teaches the lost han.
    same_points = supply.of(300, yaku=["honitsu"], han=4, fu=40, limitTier="mangan", open=True, callTypes=["pon"])

    drill = shipped_drill("open-hand-han", supply.hands)

    assert {cell: len(drawn_ids(drill) & ids(hands)) for cell, hands in made.items()} == quotas
    assert not drawn_ids(drill) & ids(same_points)


def test_big_hands_takes_haneman_and_above_by_han_and_150_yakuman_hands_of_the_kinds_the_spec_names():
    supply = Supply()
    for han, tier in [(6, "haneman"), (7, "haneman"), (8, "baiman"), (9, "baiman"), (10, "baiman"), (11, "sanbaiman"),
                      (12, "sanbaiman")]:
        supply.of(400, han=han, limitTier=tier)
    supply.of(100, han=13, limitTier="kazoe-yakuman")
    supply.of(400, han=5, limitTier="mangan")
    kinds = {"suuankou": 30, "kokushi-musou": 30, "daisangen": 30, "shousuushii": 20, "suuankou-tanki": 15,
             "tsuuiisou": 7, "chinroutou": 5, "ryuuiisou": 5, "chuuren-poutou": 5, "kokushi-musou-13-wait": 2,
             "daisuushii": 1}
    for key in kinds:
        supply.of(50, han=13, limitTier="yakuman", yaku=[key])

    big_hands = shipped_drill("big-hands", supply.hands)

    base = [hand for hand in supply.hands if hand["id"] in big_hands.base_ids]
    assert Counter(hand["plainValues"]["han"] for hand in base) == {6: 190, 7: 145, 8: 145, 9: 100, 10: 100, 11: 75,
                                                                     12: 50, 13: 45}
    extras = [hand for hand in supply.hands if hand["id"] in big_hands.yakuman_ids]
    assert {key: sum(1 for hand in extras if hand["plainValues"]["yaku"] == [key]) for key in kinds} == kinds
    assert (len(big_hands.base_ids), len(big_hands.yakuman_ids), big_hands.short_by) == (850, 150, 0)


@pytest.mark.parametrize("key, tsumo", [("tsumo-payments", True), ("ron-payments", False)])
def test_the_payment_drills_hold_40_percent_dealer_hands_in_every_part_and_20_yakuman_hands_on_top(key, tsumo):
    supply = Supply()
    for dealer in (True, False):
        for han in range(1, 5):
            for fu in (20, 25, 30, 40, 50, 60, 70):
                supply.of(400, han=han, fu=fu, tsumo=tsumo, dealer=dealer)
        for tier, han in [("mangan", 5), ("haneman", 6), ("baiman", 8), ("sanbaiman", 11), ("kazoe-yakuman", 13)]:
            supply.of(300, han=han, limitTier=tier, tsumo=tsumo, dealer=dealer)
        supply.of(300, han=13, limitTier="yakuman", yaku=["daisangen"], tsumo=tsumo, dealer=dealer)
    # The other way of winning is never in the drill, yakuman or not.
    supply.of(500, tsumo=not tsumo)
    supply.of(500, han=13, limitTier="yakuman", yaku=["suuankou"], tsumo=not tsumo)

    drill = shipped_drill(key, supply.hands)

    base = [hand for hand in supply.hands if hand["id"] in drill.base_ids]
    extras = [hand for hand in supply.hands if hand["id"] in drill.yakuman_ids]
    assert (len(base), len(extras)) == (1000, 20)
    assert (sum(hand["plainValues"]["dealer"] for hand in base), sum(hand["plainValues"]["dealer"] for hand in extras)) == (400, 8)
    assert all(hand["plainValues"]["tsumo"] == tsumo for hand in base + extras)
    cell_30_fu = Counter((hand["plainValues"]["han"], hand["plainValues"]["dealer"]) for hand in base
                         if hand["plainValues"]["fu"] == 30 and hand["plainValues"]["han"] <= 4)
    common = 80 if not tsumo else 90
    assert cell_30_fu[(3, True)] == round(common * 0.4) and cell_30_fu[(3, False)] == common - round(common * 0.4)
