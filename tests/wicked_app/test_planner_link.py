import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.wicked_app.api import create_app
from app.wicked_app.database import connect_database, initialize_database, replace_character_classes, upsert_catalogue_item
from app.wicked_app.settings import AppSettings


ANY_HELMET, ANY_GLOVES = 3910856214, 2462097032  # taken from public builds of the site
WHITE, BLUE, PLAGUED, GOLD = 0, 1, 2, 3
MAIN, HELMET, GLOVES, TOOL = 0, 2, 4, 9


def _hash(text):
    value = 0x811C9DC5
    for character in text:
        value = ((value ^ ord(character)) * 0x01000193) % 2**32
    return value


def _number(value):
    found = bytearray()
    while value > 127:
        found.append(value % 128 + 128)
        value //= 128
    return bytes([*found, value])


def _id(value):
    return (_hash(value) if isinstance(value, str) else value).to_bytes(4, "little")


def _gear(item, rarity=BLUE, enchantments=(), gems=(), runes=()):
    return b"".join(
        [
            _id(item), _number(1), bytes([rarity, 100]),
            _number(len(enchantments)), *(_id(entry) + _number(300) + b"\0" for entry in enchantments),
            _number(len(gems)), *(_id(entry) + b"\0" for entry in gems),
            _number(len(runes)), *(_id(entry) for entry in runes),
        ]
    )


def _code(name="Storm", traits=(), cores=(), gear=None):
    gear = gear or {}
    traits = [*traits, *[0] * (6 - len(traits))]
    parts = [
        _number(len(name.encode())), name.encode(), _number(30), _number(200), *map(_id, traits),
        _number(len(cores)), *map(_id, cores), _number(sum(1 << place for place in gear)), *(gear[place] for place in sorted(gear)),
    ]
    return "NM3" + base64.urlsafe_b64encode(b"".join(parts)).decode().rstrip("=")


def _record(record_type, guid, name, category=None, item_type=None, text=None, kind=0, fits=0):
    return {
        "catalogue_id": f"{record_type}:{guid}",
        "record_type": record_type,
        "display_name": name,
        "category_slug": category,
        "item_type": item_type,
        "raw_identifiers": [name.lower(), f"assetGuid:{guid}"],
        "modifier_data": {"effectText": text, "enchantmentKind": kind, "fits": fits} if text else {},
    }


@pytest.fixture
def client(tmp_path: Path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))
    connection = connect_database(tmp_path / "data" / "wicked.sqlite3")
    for record in (
        _record("item", 11, "Club", "weapons", "WeaponStaticDataAsset"),
        _record("item", 12, "Hood", "armor", "HelmDataAsset"),
        _record("item", 13, "Ruby", "gems", "EnchantGemItemDataAsset"),
        _record("item", 14, "Pickaxe", "tools", "ToolDataAsset"),
        _record("rune", 15, "Dash", "runes", "HeroRuneDataAsset"),
        _record("item", 16, "songOfSpring", "other-items", "WeaponStaticDataAsset"),
        _record("item", 17, "clearRuby", "gems", "EnchantGemItemDataAsset"),
        _record("enchantment-ref", 21, "health", text="Health increased by {0}", fits=18),
        _record("enchantment-ref", 22, "gold", text="Attacks explode", kind=3, fits=2),
        _record("enchantment-ref", 23, "drawback", text="Focus Gain Decreased", kind=2, fits=18),
        _record("enchantment-ref", 25, "plagued", text="Gain {0} Health on Parry", kind=1, fits=18),
        _record("enchantment-ref", 26, "trait", text="Durable", kind=4, fits=18),
    ):
        upsert_catalogue_item(connection, record)
    names = {7: "monkClass", 1: "monkReworkTraitIronSkin", 8: "frostMageClass", 9: "stormbringerClass"}
    monk = {"number": 8, "traits": [[1, 150]], "runes": [[15, 100]]}
    others = {guid: {"number": guid + 10, "traits": [], "runes": []} for guid in (8, 9)}
    replace_character_classes(connection, names, {7: monk, **others})
    connection.close()
    return client


def _read(client, link):
    return client.post("/api/builds/planner-link", json={"link": link})


def _problem(client, link):
    response = _read(client, link)
    assert response.status_code == 422
    return response.json()["detail"]


def test_a_link_fills_a_build_and_saves_nothing(client):
    club = _gear("i:11", GOLD, ["e:22"], ["i:13", 0], ["r:monk:dash"])
    code = _code("Stormé", ["t:monkReworkTraitIronSkin"], gear={MAIN: club, HELMET: _gear("i:12", BLUE, ["e:21", "e:21"])})

    draft = _read(client, f"  https://nomuffinsforthewicked.com/planner#b={code}\n").json()

    weapon, hood = draft["build"]["pieces"]
    assert (draft["build"]["name"], draft["build"]["traits"], draft["notes"]) == ("Stormé", [{"id": "1", "name": "Iron Skin"}], [])
    assert (weapon["slot"], weapon["catalogueId"], weapon["name"], weapon["rarity"]) == ("weapon", "item:11", "Club", "legendary")
    assert [effect["label"] for effect in weapon["effects"]] == ["Attacks explode"]
    assert (weapon["gems"], weapon["runes"]) == ([{"id": "item:13", "name": "Ruby"}], [{"id": "rune:15", "name": "Dash"}])
    assert (hood["slot"], hood["rarity"], len(hood["effects"])) == ("helmet", "magical", 1)
    assert client.get("/api/builds").json()["builds"] == []


def test_a_draft_can_be_saved_with_its_traits(client):
    draft = _read(client, _code(traits=["t:monkReworkTraitIronSkin"], gear={HELMET: _gear("i:12", WHITE)})).json()["build"]

    payload = client.post("/api/builds", json=draft).json()

    assert payload["builds"][0]["traits"] == [{"id": "1", "name": "Iron Skin"}]
    assert payload["classes"][0]["traits"][0]["id"] == "1"


def test_any_armour_and_white_items_leave_the_choice_open(client):
    pieces = _read(client, _code(gear={HELMET: _gear(ANY_HELMET, WHITE), GLOVES: _gear(ANY_GLOVES, WHITE)})).json()["build"]["pieces"]

    assert [(piece["slot"], piece["catalogueId"], piece["name"], piece["rarity"]) for piece in pieces] == [
        ("helmet", None, "", "any"),
        ("gloves", None, "", "any"),
    ]


def test_items_without_a_name_in_the_game_are_kept_and_named(client):
    draft = _read(client, _code(gear={MAIN: _gear("i:16", BLUE, ["e:21"], ["i:17"])})).json()

    [piece] = draft["build"]["pieces"]
    assert (piece["slot"], piece["catalogueId"], piece["name"]) == ("weapon", "item:16", "Song Of Spring")
    assert (len(piece["effects"]), piece["gems"]) == (1, [{"id": "item:17", "name": "Clear Ruby"}])
    assert draft["notes"] == ["The game has no proper name yet for Song Of Spring, Clear Ruby. You may not be able to find this in the game."]


@pytest.mark.parametrize("class_name", ["monk", "frost-mage", "storm-bringer"])
def test_runes_are_found_with_the_class_names_of_the_planner(client, class_name):
    [piece] = _read(client, _code(gear={MAIN: _gear("i:11", WHITE, runes=[f"r:{class_name}:dash"])})).json()["build"]["pieces"]

    assert piece["runes"] == [{"id": "rune:15", "name": "Dash"}]


def test_what_is_left_out_is_named(client):
    gear = {MAIN: _gear("i:11", BLUE, ["e:23"]), HELMET: _gear("i:999"), TOOL: _gear("i:14")}

    draft = _read(client, _code(cores=["c:sharp"], gear=gear)).json()

    assert [piece["name"] for piece in draft["build"]["pieces"]] == ["Club"]
    notes = " ".join(draft["notes"])
    assert "Left out for Club" in notes and "Focus Gain Decreased" in notes
    assert "1 part" in notes
    assert "cores and tools" in notes


@pytest.mark.parametrize(
    ("link", "words"),
    [
        ("https://nomuffinsforthewicked.com/builds/abc", "Open in planner"),
        ("https://www.norestforthewicked.gg/ptr/planner/abc", "only a number"),
        ("NM2abcdef", "older"),
        ("NM4abcdef", "newer"),
        ("hello", "Copy build link"),
        ("NM3", "not complete"),
        ("NM3!!!!", "not complete"),
        ("NM3" + "_" * 200, "not complete"),
        (_code(gear={MAIN: _gear("i:11")})[:-8], "not complete"),
        ("NM3" + "A" * 9000, "too long"),
    ],
)
def test_a_wrong_link_says_what_to_do(client, link, words):
    assert words in _problem(client, link)


def test_a_plagued_item_gets_its_plagued_enchantment_but_not_the_drawback(client):
    draft = _read(client, _code(gear={HELMET: _gear("i:12", PLAGUED, ["e:21", "e:25", "e:23"])})).json()

    [hood] = draft["build"]["pieces"]
    assert [effect["label"] for effect in hood["effects"]] == ["Health increased by X", "Gain X Health on Parry"]
    assert draft["notes"] == ["Left out for Hood, because a build here cannot ask for it: Focus Gain Decreased"]


def test_old_traits_and_drawbacks_cannot_be_chosen_for_a_build(client):
    rarities = {entry["key"]: entry["rarity"] for entry in client.get("/api/lookup").json()["enchantments"]}

    assert rarities == {"health increased": "magical", "attacks explode": "legendary", "gain health on parry": "plagued"}


def test_a_saved_build_keeps_an_old_trait(client):
    old = {"name": "Old", "pieces": [{"slot": "helmet", "rarity": "plagued", "effects": [{"key": "durable", "label": "Durable"}]}]}

    saved = client.post("/api/builds", json=old).json()

    assert saved["builds"][0]["pieces"][0]["effects"] == [{"key": "durable", "label": "Durable"}]
    assert saved["advice"]["pieces"][0]["effects"][0]["label"] == "Durable"


def test_a_link_needs_the_game_data(tmp_path: Path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))

    assert "Settings" in _problem(client, _code())


def test_builds_of_an_older_version_get_a_place_for_traits(tmp_path: Path):
    connection = connect_database(tmp_path / "old.sqlite3")
    connection.execute("create table builds (id integer primary key, name text not null, pieces text not null, active integer not null default 0)")
    connection.execute("insert into builds (name, pieces) values ('Old', '[]')")

    initialize_database(connection)
    initialize_database(connection)

    assert connection.execute("select name, traits from builds").fetchone()[:] == ("Old", "[]")


def test_a_name_shows_its_numbers_as_x_also_in_a_build_from_before(client, tmp_path):
    connection = connect_database(tmp_path / "data" / "wicked.sqlite3")
    upsert_catalogue_item(connection, _record("enchantment-ref", 24, "taint", text="Gain Taint for {0} seconds after Kill", fits=18))
    connection.close()
    key = "gain taint for seconds after kill"
    old = {"name": "Old", "pieces": [{"slot": "helmet", "effects": [{"key": key, "label": "Gain Taint for seconds after Kill"}]}]}

    [hood] = _read(client, _code(gear={HELMET: _gear("i:12", BLUE, ["e:24"])})).json()["build"]["pieces"]
    [need] = client.post("/api/builds", json=old).json()["advice"]["pieces"][0]["effects"]

    assert hood["effects"] == [{"key": key, "label": "Gain Taint for X seconds after Kill"}]
    assert need["label"] == "Gain Taint for X seconds after Kill"
