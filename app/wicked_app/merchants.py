from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any


VENDOR_STOCK, VENDOR_TRADE, VENDOR_BUYBACK = "vendor_stock", "vendor_trade", "vendor_buyback"
MERCHANT_STORAGE_KINDS = (VENDOR_STOCK, VENDOR_TRADE, VENDOR_BUYBACK)
SHOP_LEVEL_REACHED = 2
RESTOCK_NAME = re.compile(r"(?P<merchant>\w+?)(?:Level(?P<level>\d+)|(?P<early>Early))?RestockActivity")
SHOP_LEVEL_NAME = re.compile(r"(?P<merchant>\w+?)VendorLevel(?P<level>\d+)")


@dataclass(frozen=True)
class Merchants:
    activity_names: dict[int, str] = field(default_factory=dict)
    trade_costs: dict[int, list[list[int]]] = field(default_factory=dict)
    item_names: dict[int, str] = field(default_factory=dict)
    first_talks: dict[int, list[list[int]]] = field(default_factory=dict)

    def closed_shops(self, world_events: dict[int, int]) -> set[str]:
        """A save has the goods of every shop from the start, but a shop opens with the first talk."""
        if not world_events:
            return set()
        talks: dict[str, list[list[int]]] = {}
        for guid, entries in self.first_talks.items():
            if found := RESTOCK_NAME.fullmatch(self.activity_names.get(guid, "")):
                talks.setdefault(readable_name(found["merchant"]), []).extend(entries)
        return {
            merchant
            for merchant, entries in talks.items()
            if all(world_events.get(event, 0) & state == 0 for event, state in entries)
        }

    def describe(self, snapshot: dict[str, Any], activity_statuses: dict[int, int]) -> dict[str, object]:
        kind = snapshot.get("storageKind")
        if kind not in (VENDOR_STOCK, VENDOR_TRADE):
            return {}
        found = RESTOCK_NAME.fullmatch(self.activity_names.get(int(snapshot.get("activityGuid") or 0), ""))
        if kind == VENDOR_TRADE:
            return self._describe_trade(snapshot, found)
        if found is None:
            return {}

        merchant = readable_name(found["merchant"])
        stock_level = stock_level_of(found)
        shop_level = self._shop_level(found["merchant"], activity_statuses)
        if shop_level is None:
            return {"merchant": merchant}
        return {
            "merchant": merchant,
            "stockLevel": stock_level,
            "shopLevel": shop_level,
            "inStock": stock_level == self._sold_stock_level(found["merchant"], shop_level),
        }

    def _describe_trade(self, snapshot: dict[str, Any], found: re.Match[str] | None) -> dict[str, object]:
        merchant = readable_name(found["merchant"]) if found else "a merchant"
        costs = self.trade_costs.get(int(snapshot.get("tradeOfferGuid") or 0), [])
        return {
            "merchant": merchant,
            "tradePrice": [
                {"id": guid, "count": count, "name": self.item_names.get(guid, "unknown item")} for guid, count in costs
            ],
        }

    def _sold_stock_level(self, merchant: str, shop_level: int) -> int | None:
        # Willem has four shop levels and three stock lists, so his last list stays in use.
        return max((level for level in self._stock_levels.get(merchant, []) if level <= shop_level), default=None)

    def _shop_level(self, merchant: str, activity_statuses: dict[int, int]) -> int | None:
        levels = self._shop_levels.get(merchant)
        if levels is None:
            return None
        return max((level for level, guid in levels.items() if activity_statuses.get(guid) == SHOP_LEVEL_REACHED), default=0)

    # There are thousands of activity names and hundreds of shop items, so the names are searched once.
    @cached_property
    def _stock_levels(self) -> dict[str, list[int]]:
        levels: dict[str, list[int]] = {}
        for name in self.activity_names.values():
            if found := RESTOCK_NAME.fullmatch(name):
                levels.setdefault(found["merchant"], []).append(stock_level_of(found))
        return levels

    @cached_property
    def _shop_levels(self) -> dict[str, dict[int, int]]:
        levels: dict[str, dict[int, int]] = {}
        for guid, name in self.activity_names.items():
            if found := SHOP_LEVEL_NAME.fullmatch(name):
                levels.setdefault(found["merchant"], {})[int(found["level"])] = guid
        return levels


def stock_level_of(found: re.Match[str]) -> int:
    return 0 if found["early"] else int(found["level"] or 1)


def readable_name(name: str) -> str:
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).split()
    return " ".join("and" if word == "And" else word.capitalize() for word in words)
