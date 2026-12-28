from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from app.wicked_app.activities import replace_activities
from app.wicked_app.cerimal import _activity_inventory_snapshots
from app.wicked_app.database import connect_database, initialize_database, upsert_catalogue_item, upsert_owned_item
from app.wicked_app.game_ui import PictureWriter
from app.wicked_app.player_items import player_items
from app.wicked_app.save_import import inventory_snapshot_owned_candidates
from app.wicked_app.unity_catalogue import read_activities


BOUNTY, CHALLENGE, INACTIVE_BOUNTY, SHOP, UNKNOWN_BOUNTY = 4583736952997647621, 2, 3, 4, 5
HAT, GLOVES, SWORD, AXE = 111, 222, 333, 444


def _state(activity: int, **fields) -> dict[str, object]:
    return {"Activity": {"Id": activity}, **fields}


def _rewards(activity: int, *items: int) -> dict[str, object]:
    return _state(activity, GeneratedRandomRewardEntries=[{"Item": _item(guid)} for guid in items])


def _item(guid: int) -> dict[str, object]:
    return {"ItemData": {"Id": guid}, "Rarity": 1, "Level": 6, "Stack": {"Count": 1}, "Durability": {"Durability": 100}}


SAVED_ACTIVITIES = {
    "ActivityStates": [
        *(_state(activity, ActivityStatus=2) for activity in (BOUNTY, CHALLENGE, SHOP, UNKNOWN_BOUNTY)),
        _state(INACTIVE_BOUNTY, ActivityStatus=0),
    ],
    "BountyActivityPersistentStates": [_state(BOUNTY), _state(INACTIVE_BOUNTY), _state(UNKNOWN_BOUNTY)],
    "ChallengeActivityPersistentStates": [_state(CHALLENGE)],
    "VendorInventoryRestockActivityPersistentStates": [{"ActivityGuid": {"Id": SHOP}, "Inventory": {"Items": [_item(HAT)]}}],
    "ActivityRewardDistributionPersistentStates": [
        _rewards(BOUNTY, HAT),
        _rewards(CHALLENGE, GLOVES),
        _rewards(INACTIVE_BOUNTY, SWORD),
        _rewards(SHOP, HAT),
        _rewards(UNKNOWN_BOUNTY, AXE),
    ],
}


def _cards(database: Path, known_activities: dict[int, dict[str, str | None]]) -> dict[tuple[str, str], dict[str, object]]:
    connection = connect_database(database)
    initialize_database(connection)
    replace_activities(connection, known_activities)
    catalogue = [
        {"catalogue_id": f"local:item:{name}", "display_name": name, "category_slug": "armor", "asset_guid": guid}
        for name, guid in (("Hat", HAT), ("Gloves", GLOVES), ("Sword", SWORD), ("Axe", AXE))
    ]
    for item in catalogue:
        upsert_catalogue_item(connection, {**item, "record_type": "item", "extraction_status": "unity-qdb"})
    for candidate in inventory_snapshot_owned_candidates(
        Path("Realm_1.cerimal"),
        import_run_id="run",
        inventory_items=_activity_inventory_snapshots(SAVED_ACTIVITIES),
        catalogue_asset_guid_items=catalogue,
        catalogue_asset_guid_enchantments=[],
    ):
        upsert_owned_item(connection, candidate)
    return {(card["place"], card["name"]): card for card in player_items(connection)["items"]}


def test_a_reward_names_its_active_bounty_or_challenge(tmp_path: Path):
    predator = {"name": "Predator or Prey", "area": "Mariner's Keep", "goal": None, "picture": "assets/ui/activity-ironfurMantle.png"}
    plunder = {"name": "Plunder Seeker", "area": None, "goal": "Loot Chests", "picture": None}

    cards = _cards(tmp_path / "wicked.sqlite3", {BOUNTY: predator, CHALLENGE: plunder})

    assert {place: card["activity"] for place, card in cards.items()} == {
        ("shop", "Hat"): None,
        ("reward", "Hat"): {"id": str(BOUNTY), "kind": "bounty", **predator},
        ("reward", "Gloves"): {"id": str(CHALLENGE), "kind": "challenge", **plunder},
        ("reward", "Axe"): {"id": str(UNKNOWN_BOUNTY), "kind": "bounty", "name": "Bounty", "area": None, "goal": None, "picture": None},
    }


def _sprite(name: str) -> SimpleNamespace:
    return SimpleNamespace(
        type=SimpleNamespace(name="Sprite"),
        peek_name=lambda: name,
        read=lambda: SimpleNamespace(image=Image.new("RGB", (512, 512), "red")),
    )


def _game_activity(guid: int, name: str, title: int, description: int, icon: int = 0) -> dict[str, object]:
    return {
        "m_Name": name,
        "AssetGuid": {"Value": guid},
        "LocalizedName": {"m_PathID": title},
        "LocalizedDescription": {"m_PathID": description},
        "MenuIcon": {"m_PathID": icon},
    }


def test_the_game_gives_the_name_place_goal_and_picture_of_an_activity(tmp_path: Path):
    messages = {
        1: {"English": "Predator or Prey"},
        2: {"English": "Make him your trophy, Cerim.\n\n<color=#89888b>Location:</color>"},
        3: {"English": "Plunder Seeker"},
        4: {"English": "Steal it back.\n\n<color=#89888b>OBJECTIVE:</color>\n<color=#f2e6bd>Loot Chests</color>"},
        5: {"English": "Sacra Surveyor"},
    }
    activities = [
        _game_activity(BOUNTY, "marinersKeepHuntsmenBounty", 1, 2, icon=10),
        _game_activity(CHALLENGE, "lootChestsTier1Challenge", 3, 4, icon=99),
        _game_activity(INACTIVE_BOUNTY, "patrolShallowsChallenge", 5, 2),
        _game_activity(SHOP, "filmoreLevel1RestockActivity", 0, 0),
    ]

    with PictureWriter() as pictures:
        found = read_activities(activities, messages, {10: _sprite("ironfurMantle")}, tmp_path, pictures)

    assert found == {
        BOUNTY: {"name": "Predator or Prey", "area": "Mariner's Keep", "goal": None, "picture": "assets/ui/activity-ironfurMantle.png"},
        CHALLENGE: {"name": "Plunder Seeker", "area": None, "goal": "Loot Chests", "picture": None},
        INACTIVE_BOUNTY: {"name": "Sacra Surveyor", "area": "The Shallows", "goal": None, "picture": None},
    }
    assert Image.open(tmp_path / "activity-ironfurMantle.png").size == (160, 160)
