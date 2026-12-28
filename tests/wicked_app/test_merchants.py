from __future__ import annotations

import pytest

from app.wicked_app.cerimal import _activity_inventory_snapshots, _buyback_snapshots
from app.wicked_app.database import (
    connect_database,
    initialize_database,
    merchant_sources,
    owned_source_kind,
    replace_merchant_sources,
)
from app.wicked_app.merchants import Merchants, readable_name


MERCHANTS = Merchants(
    activity_names={
        10: "filmoreEarlyRestockActivity",
        11: "filmoreLevel1RestockActivity",
        13: "filmoreLevel3RestockActivity",
        21: "filmoreVendorLevel1",
        22: "filmoreVendorLevel2",
        30: "finleyRestockActivity",
        40: "miraAndMeriLevel1RestockActivity",
    },
    trade_costs={50: [[5, 1]]},
    item_names={5: "Left Thumb"},
    first_talks={10: [[900, 3]], 11: [[901, 4]], 30: [[902, 8]]},
)


def _item(guid):
    return {
        "ItemData": {"Id": guid},
        "Rarity": 3,
        "Level": 2,
        "Stack": {"Count": 1},
        "Durability": {"Durability": 100},
    }


@pytest.mark.parametrize(
    ("activity", "label", "in_stock"),
    [
        (10, "Filmore, early stock, shop is level 1", False),
        (11, "Filmore, in stock now", True),
        (13, "Filmore, level 3 stock, shop is level 1", False),
        (40, "Mira and Meri's shop", None),
        (99, "Vendor stock", None),
    ],
)
def test_shop_items_name_the_merchant_and_whether_the_shop_has_that_level(activity, label, in_stock):
    source = MERCHANTS.describe({"storageKind": "vendor_stock", "activityGuid": str(activity)}, {21: 2, 22: 1})

    assert source["storageLabel"] == label
    assert source.get("inStock") is in_stock


def test_shop_without_its_own_stock_list_keeps_selling_the_last_one():
    merchants = Merchants({1: "willemLevel2RestockActivity", 2: "willemLevel3RestockActivity", 3: "willemVendorLevel4"})

    [level_two, level_three] = [
        merchants.describe({"storageKind": "vendor_stock", "activityGuid": str(guid)}, {3: 2})["inStock"]
        for guid in (1, 2)
    ]

    assert (level_two, level_three) == (False, True)


@pytest.mark.parametrize(
    ("world_events", "closed"),
    [
        ({}, set()),
        ({1: 1}, {"Filmore", "Finley"}),
        ({900: 1}, {"Finley"}),
        ({901: 4, 902: 7}, {"Finley"}),
        ({901: 1, 902: 8}, {"Filmore"}),
    ],
    ids=["save without events", "nobody met", "met at the first place", "met later, only seen the other", "met one"],
)
def test_a_shop_is_closed_until_the_first_talk_with_its_merchant(world_events, closed):
    assert MERCHANTS.closed_shops(world_events) == closed


def test_trade_offers_name_the_merchant_and_the_price():
    [snapshot] = _activity_inventory_snapshots(
        {
            "TradeOfferStockPersistentStates": [
                {
                    "Activity": {"Id": 30},
                    "Offers": [
                        {"Offer": {"Id": 50}, "RemainingStock": 1, "Reward": _item(111)},
                        {"Offer": {"Id": 51}, "RemainingStock": 0, "Reward": _item(222)},
                    ],
                }
            ]
        }
    )

    assert snapshot["assetGuid"] == "111"
    assert MERCHANTS.describe(snapshot, {})["storageLabel"] == "Trade with Finley for 1 x Left Thumb"


def test_sold_items_are_buybacks_and_not_storage():
    [snapshot] = _buyback_snapshots({"PlayerBuybacks": [{"Inventory": {"Items": [_item(111)]}}]})

    assert snapshot["storageKind"] == "vendor_buyback"
    assert MERCHANTS.describe(snapshot, {}) == {"storageLabel": "Sold, can buy back"}


def test_items_found_by_guessing_have_no_known_place():
    assert owned_source_kind("Realm.cerimal", {"itemPath": "PersistentItemInstance@byte:12"}) == "unknown"
    assert owned_source_kind("Realm.cerimal", {"itemPath": "PersistentInventories[1].Inventory.Items[0]"}) == "realm"


def test_merchant_sources_are_replaced_by_each_catalogue_build(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    replace_merchant_sources(connection, {1: "old"}, {2: [[3, 4]]}, {1: [[5, 6]]})
    replace_merchant_sources(connection, {10: "new"}, {20: [[30, 40]]}, {10: [[50, 60]]})

    assert merchant_sources(connection) == ({10: "new"}, {20: [[30, 40]]}, {10: [[50, 60]]})


def test_readable_name():
    assert readable_name("miraAndMeri") == "Mira and Meri"
