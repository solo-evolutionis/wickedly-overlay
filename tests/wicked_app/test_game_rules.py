import io
import struct

import msgpack
import pytest
import zstandard

from app.wicked_app import save_import as save_import_module
from app.wicked_app.database import _modifier_quality_score
from app.wicked_app.game_build import GAME_DATA_DIR, SAVE_DICTIONARY_SIZE
from app.wicked_app.game_rules import (
    EnchantmentValues,
    GameRules,
    add_game_rules,
    parse_game_rules,
    read_game_rules,
    template_shows_value,
    value_at_level,
)
from app.wicked_app.owned_display import _build_modifier_display


HERO_STAT = bytes.fromhex("4edd3a7a") + bytes(12)
EFFECT = bytes.fromhex("a39b9cd3") + bytes(12)
FLAT_AMOUNT = bytes.fromhex("37c02350") + bytes(12)


def _scaling(*points):
    keys = b"\x00\x0c" + b"".join(struct.pack("<qq", int(x * 65536), round(y * 65536)) for x, y in points)
    return {"Scaling": {"Keys": msgpack.ExtType(42, keys), "Events": []}}


def _record(guid, **fields):
    return [msgpack.ExtType(100, bytes(16)), {**fields, "Identifier": {"Path": "", "Guid": {"Value": guid}}}]


def _entry(type_id, **fields):
    return [msgpack.ExtType(100, type_id), fields]


def _stat(stat, modification, *points):
    return _entry(HERO_STAT, StatType=stat, ModificationType=modification, ScalingData=_scaling(*points))


def _enchantment(guid, modifier_guid):
    return _record(
        guid, DropLevel=1, TwoHandedDoubleScaling=True, ModifierDataRef={"Id": {"Value": modifier_guid}}
    )


def _database(*modifiers):
    records = [_record(9, HandType=2), _record(8, HandType=1)]
    for index, entries in enumerate(modifiers, start=1):
        records += [_enchantment(index, 100 + index), _record(100 + index, Modifiers=entries)]
    return msgpack.packb(records)


def _values(*entries):
    return parse_game_rules(io.BytesIO(_database(list(entries)))).enchantments.get(1)


def test_values_come_from_the_linked_modifier():
    rules = parse_game_rules(io.BytesIO(_database([_stat(86, 0, (0, 0.3), (10, 0.5))])))

    assert rules.enchantments[1] == EnchantmentValues(((0, 30), (10, 50)), "percent", True)
    assert rules.enchantment_modifiers == {1: 101}
    assert rules.two_handed_items == {9}


@pytest.mark.parametrize(
    ("entry", "kind", "last"),
    [
        (_stat(53, 0, (0, -10), (3, -25)), "flat", 25),
        (_stat(55, 0, (0, 1), (10, 3.5)), "flat", 35),
        (_stat(1, 1, (0, 0.1), (10, 0.2)), "percent", 20),
        (
            _entry(EFFECT, Payload={"Payloads": [_entry(EFFECT, Amount=_entry(FLAT_AMOUNT, ScalingData=_scaling((0, 5), (10, 15))))]}),
            "flat",
            15,
        ),
    ],
    ids=["added weight", "poise", "multiplied stamina", "flat amount"],
)
def test_values_use_the_unit_that_the_game_shows(entry, kind, last):
    values = _values(entry)

    assert (values.value_kind, values.curve[-1][1]) == (kind, last)


def test_values_are_left_out_when_the_shown_number_is_unclear():
    chance = _stat(86, 0, (0, 0.3), (10, 0.5))
    chance[1]["Event"] = _entry(EFFECT, MetaConditions={"Chance": {"ChanceCurve": {}}})

    assert _values(chance) is None
    assert _values(_stat(86, 0, (0, 0.3))) is None
    assert _values(_entry(EFFECT, Payload=None)) is None


def test_value_at_level_follows_the_curve_and_stops_at_its_ends():
    assert value_at_level([[0, 30], [10, 50]], 2) == 34
    assert value_at_level([[0, 10], [3, 25]], 2) == 20
    assert value_at_level([[0, 10], [3, 25]], 9) == 25


def test_template_shows_value():
    assert template_shows_value("Bomb Damage increased by {0}")
    assert not template_shows_value("Gain Taint for {0} seconds after Kill")
    assert not template_shows_value("Perfect Dodges grant Slipstream")


def test_read_game_rules_uses_the_dictionary_of_the_installed_game(tmp_path):
    data = tmp_path / GAME_DATA_DIR
    payload = _database([_stat(86, 0, (0, 0.3), (10, 0.5))])
    raw_dictionary = zstandard.train_dictionary(4096, [payload + bytes([n % 256]) * (n % 50) for n in range(400)], dict_id=77)
    dictionary = raw_dictionary.as_bytes().ljust(SAVE_DICTIONARY_SIZE, b"\0")
    compressor = zstandard.ZstdCompressor(dict_data=zstandard.ZstdCompressionDict(dictionary))
    for path, content in {
        data / "il2cpp_data" / "Metadata" / "global-metadata.dat": b"before" + dictionary + b"after",
        data / "StreamingAssets" / "quantumDatabase.bin": b"MOON_QDB" + bytes(50) + compressor.compress(payload),
    }.items():
        path.parent.mkdir(parents=True)
        path.write_bytes(content)

    assert read_game_rules(tmp_path).enchantments[1].curve == ((0, 30), (10, 50))
    assert read_game_rules(tmp_path / "missing") is None


def _catalogue_items():
    rules = GameRules(
        enchantments={1: EnchantmentValues(((0, 30), (10, 50)), "percent", True)},
        enchantment_modifiers={1: 101},
        two_handed_items=frozenset({9}),
    )
    return add_game_rules(
        [
            {
                "catalogue_id": "local:enchantment:bomb",
                "record_type": "enchantment-ref",
                "display_name": "Bomb",
                "category_slug": "enchantments",
                "raw_identifiers": ["bomb", "assetGuid:1"],
                "modifier_data": {"enchantmentId": "bomb"},
            },
            {
                "catalogue_id": "local:item:hammer",
                "record_type": "item",
                "display_name": "Hammer",
                "category_slug": "weapons",
                "raw_identifiers": ["hammer", "assetGuid:9"],
            },
        ],
        rules,
        {101: "Bomb Damage increased by {0}"},
    )


def _roll(level=None, exalt=0, two_handed=False, quality=None):
    enchantment = _catalogue_items()[0]["modifier_data"]
    record = {**enchantment, "display_name": enchantment["effectText"], "template": enchantment["effectText"]}
    [roll] = save_import_module._snapshot_modifier_rolls(
        {
            "enchantmentGuids": ["1"],
            "enchantmentLevels": [level],
            "enchantmentExaltStacks": [exalt],
            "enchantmentQualities": [quality],
        },
        {1: record},
        two_handed=two_handed,
    )
    return roll


def test_saved_level_gives_a_value_and_a_score():
    roll = _roll(2)
    display = _build_modifier_display(roll)

    assert display["displayText"] == "34% (range 30%-50%)"
    assert _modifier_quality_score(roll, display) == pytest.approx(0.2)


def test_older_quality_rolls_do_not_use_the_ranges_of_this_build():
    roll = _roll(quality="9223325240971522048")

    assert (roll["display_name"], roll["value_text"]) == ("Bomb Damage increased by {0}", "Quality 50%")
    assert "range" not in roll


def test_modifier_row_shows_the_range_of_all_variants():
    low, high = EnchantmentValues(((0, 10), (3, 25)), "flat"), EnchantmentValues(((0, 5), (3, 10)), "flat")
    [item] = add_game_rules(
        [
            {
                "record_type": "enhancement",
                "raw_identifiers": ["assetGuid:101"],
                "modifier_data": {"modifierSubtype": "enchantment", "template": "Weight reduced by {0}"},
            }
        ],
        GameRules(modifiers={101: low, 102: high}, enchantment_modifiers={1: 101, 2: 102}),
        {101: "Weight reduced by {0}", 102: "Weight reduced by {0}"},
    )

    assert item["modifier_data"]["range"] == {"min": 5, "max": 25}


def test_a_shared_text_names_the_status_of_its_enchantment():
    text = "{0} chance to gain {1} on Parry"
    enchantment, modifier = add_game_rules(
        [
            {"record_type": "enchantment-ref", "raw_identifiers": ["assetGuid:1"], "modifier_data": {"enchantmentId": "gainFervorOnParryChance"}},
            {"record_type": "enhancement", "raw_identifiers": ["assetGuid:101"], "modifier_data": {"modifierSubtype": "enchantment", "template": text}},
        ],
        GameRules(enchantment_modifiers={1: 101}, enchantment_limits={1: {"fits": 64, "group": 20, "enchantmentKind": 0}}),
        {101: text},
    )

    assert enchantment["modifier_data"]["effectText"] == "{0} chance to gain Fervor on Parry"
    assert enchantment["modifier_data"]["fits"] == 64
    assert modifier["modifier_data"]["template"] == modifier["display_name"] == "{0} chance to gain Fervor on Parry"


@pytest.mark.parametrize("unclear", [{"exalt": 1}, {"two_handed": True}])
def test_unproven_values_stay_not_decoded(unclear):
    roll = _roll(2, **unclear)

    assert roll["decodeStatus"] == "owned_roll_not_decoded"
    assert roll["currentValue"] is None
    assert roll["enchantmentLevel"] == 2
    assert _build_modifier_display(roll)["displayText"].startswith("34% before the ")


def test_fixed_values_are_shown_without_a_range():
    fixed = EnchantmentValues(((0, 30), (10, 30)), "percent").as_modifier_data()

    assert _build_modifier_display({**fixed, "currentValue": 30, "value_text": "30%"})["displayText"] == "30%"
    assert _build_modifier_display({"fixed": True, "decodeStatus": "owned_roll_not_decoded"})["status"] == "decoded"


def test_the_first_talk_with_a_merchant_is_read():
    def talk(*states):
        return {"Tasks": {"WorldEvents": [{"Id": {"Value": event}} for event, _state in states], "WorldEventStates": [state for _event, state in states]}}

    def option(*activities):
        return {"VendorRestockActivitySetup": {"VendorRestockLevelActivities": [{"Id": {"Value": activity}} for activity in activities]}}

    at_the_gate = _record(1, Intro=[talk((900, 1))], InteractionData={"Options": [option(10), {"VendorRestockActivitySetup": None}]})
    in_town = _record(2, Intro=[talk((901, 2)), talk((901, 4)), {"Tasks": None}], InteractionData={"Options": [option(10, 11)]})
    silent = _record(3, Intro=None, InteractionData={"Options": [option(12)]})

    first_talks = parse_game_rules(io.BytesIO(msgpack.packb([at_the_gate, in_town, silent]))).first_talks

    assert first_talks == {10: [[900, 1], [901, 2], [901, 4]], 11: [[901, 2], [901, 4]]}


def test_trade_costs_are_read():
    offer = _record(
        7,
        Cost=[{"RequiredItem": {"Id": {"Value": 5}}, "RequiredItemCount": 3}],
        RewardItem={"Id": {"Value": 6}},
    )

    assert parse_game_rules(io.BytesIO(msgpack.packb([offer]))).trade_costs == {7: [[5, 3]]}


def test_only_a_weapon_gives_its_class():
    records = [_record(8, HandType=1, CharacterClass=7), _record(9, HandType=2, CharacterClass=8), _record(10, HandType=0, CharacterClass=7), _record(11, HandType=4, CharacterClass=7)]
    rules = parse_game_rules(io.BytesIO(msgpack.packb(records)))
    items = [{"catalogue_id": str(guid), "record_type": "item", "display_name": "Item", "category_slug": "weapons", "raw_identifiers": [f"assetGuid:{guid}"]} for guid in (8, 9, 10)]

    assert rules.weapon_classes == {8: 7, 9: 8}
    assert [item.get("modifier_data") for item in add_game_rules(items, rules, {})] == [{"characterClass": 7}, {"characterClass": 8, "twoHanded": True}, None]


def test_two_handed_items_are_marked():
    assert _catalogue_items()[1]["modifier_data"] == {"twoHanded": True}


def test_a_gem_has_a_text_when_it_does_the_same_in_every_item():
    link = lambda guid: {"Id": {"Value": guid}}
    records = [_enchantment(guid, modifier) for guid, modifier in ((1, 101), (2, 101), (3, 102))]
    records += [_record(9, Enchants={0: link(1), 1: link(2)}), _record(10, Enchants={0: link(1), 1: link(3)}), _record(11, Enchants={0: link(4)})]
    rules = parse_game_rules(io.BytesIO(msgpack.packb(records)))
    gems = [{"catalogue_id": f"gem:{guid}", "record_type": "item", "display_name": "Gem", "category_slug": "gems", "raw_identifiers": ["gem", f"assetGuid:{guid}"]} for guid in (9, 10, 11)]

    stored = add_game_rules(gems, rules, {101: "Damage increased by {0}", 102: "Health increased by {0}"})

    assert [(item.get("modifier_data") or {}).get("effectText") for item in stored] == ["Damage increased by {0}", None, None]


def test_the_level_limit_is_stored_with_each_enchantment():
    limit = _record(
        7,
        ItemLevelToEnchantmentsLevelMin=_scaling((1, 0), (30, 5))["Scaling"],
        ItemLevelToEnchantmentsLevelMax=_scaling((1, 3), (35, 10))["Scaling"],
    )
    enchantment = _record(1, DropLevel=1, TwoHandedDoubleScaling=False, ModifierDataRef={"Id": {"Value": 101}}, ItemType=16, GroupType=0, Type=0)

    rules = parse_game_rules(io.BytesIO(msgpack.packb([enchantment, limit])))

    assert rules.enchantment_limits[1]["levelLimits"] == {"min": [[1, 0], [30, 5]], "max": [[1, 3], [35, 10]]}


def test_records_that_changed_leave_out_the_sources_but_keep_the_values():
    records = msgpack.unpackb(_database([_stat(86, 0, (0, 0.3), (10, 0.5))]), strict_map_key=False)
    curve = _record(50, LevelRequirementsScalingCurve=_scaling((1, 1), (4, 8))["Scaling"])

    changed = parse_game_rules(io.BytesIO(msgpack.packb([*records, curve, _record(51, LootEntries=[{}])])))

    assert changed.loot is None
    assert changed.enchantments[1].curve == ((0, 30), (10, 50))
    assert changed.curves == {"LevelRequirementsScalingCurve": [[1, 1], [4, 8]]}
