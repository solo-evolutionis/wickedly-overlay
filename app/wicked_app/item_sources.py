from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Iterator

from .equipment import HAVE, tier
from .game_rules import ITEM_LEVEL, TIER, GameRules, asset_guid, value_at_level
from .loot_records import RUNE_GROUPS, LootEntry, LootItem
from .merchants import RESTOCK_NAME, readable_name, stock_level_of


TRADE, PLACE, WEAPON, SHOP, LOOT, START = KINDS = ("trade", "place", "weapon", "shop", "loot", "start")  # the best first
RARITY_FLAGS = {"common": 1, "magical": 2, "plagued": 4, "legendary": 8}
ANY_RARITY = sum(RARITY_FLAGS.values())
NEVER_RANDOM = RARITY_FLAGS["legendary"]
SENESCHAL = "Seneschal"
NOT_KNOWN = "Source not known."
NOT_READ_YET = "The app does not know yet where this comes from."
# Only the scenes of the game tell where these loot lists are. Check them again after a game update.
PLACES_CHECKED_ON_BUILD = 37081
LOOT_LIST_PLACES = {
    1725085963558019252: (PLACE, "In a royal chest in the Black Trench"),
    3872285294918533953: (PLACE, "In a royal chest in Lowland Meadows"),
    1908529244111997382: (PLACE, "In a royal chest in Marin Woods"),
    1772059681234516813: (PLACE, "In a chest in the Black Trench"),
    960928715660854840: (PLACE, "In a dig spot in Mariner's Keep"),
    1671226740967705319: (PLACE, "Falstead Darak in the Black Trench can drop it"),
    1485658733191587624: (PLACE, "The Defender of Knellap, a bounty, can drop it"),
    3917867128702176420: (PLACE, "The Huntsman, a bounty, can drop it"),
    2787758523337913083: (PLACE, "The Plague Doctor, a bounty, can drop it"),
    4256231516590584610: (PLACE, "The Reaper, a bounty, can drop it"),
    2141793228929618128: (START, "In the first weapon rack or chest in The Shallows"),
    2519638031661512046: (START, "On the ship at the start"),
    4208664367921287992: (START, "On the ship at the start"),
}


def source_rows(
    rules: GameRules, catalogue: Iterable[dict[str, Any]], activity_names: dict[int, str], game_build: int | None
) -> list[dict[str, Any]]:
    """Where each item of the catalogue can come from, one row per source."""
    if rules.loot is None or not {TIER, ITEM_LEVEL} <= rules.curves.keys():
        return []
    ids = {guid: item for item in catalogue if item["record_type"] in ("item", "rune") and (guid := asset_guid(item["raw_identifiers"]))}
    checked = "" if game_build == PLACES_CHECKED_ON_BUILD else f", in game build {PLACES_CHECKED_ON_BUILD}"

    def rows() -> Iterator[tuple[int, dict[str, Any]]]:
        yield from _trades(rules, ids, activity_names)
        yield from _places(rules, checked)
        yield from _runes_on_weapons(rules, ids)
        yield from _shop_stock(rules, ids, activity_names)
        yield from _random_loot(rules, ids)

    empty = {"level": None, "last_level": None, "rarities": ANY_RARITY, "price": None}
    return [{"item": ids[guid]["catalogue_id"], **empty, **row} for guid, row in rows() if guid in ids]


def _shops(rules: GameRules, activity_names: dict[int, str]) -> Iterator[tuple[str, int, int]]:
    """Every director of a shop, with the merchant and the shop level of its stock."""
    for activity, directors in rules.loot.directors.items():
        if found := RESTOCK_NAME.fullmatch(activity_names.get(activity, "")):
            for director in directors:
                yield readable_name(found["merchant"]), stock_level_of(found), director


def _trades(rules: GameRules, ids: dict[int, dict[str, Any]], activity_names: dict[int, str]) -> Iterator[tuple[int, dict[str, Any]]]:
    for merchant, _level, director in _shops(rules, activity_names):
        for offer in rules.loot.offers_of_director.get(director, []):
            costs = rules.trade_costs.get(offer, [])
            if costs and all(guid in ids for guid, _count in costs):
                price = [{"item": ids[guid]["catalogue_id"], "name": ids[guid]["display_name"], "count": count} for guid, count in costs]
                yield rules.loot.rewards.get(offer), {"kind": TRADE, "place": merchant, "price": price}


def _places(rules: GameRules, checked: str) -> Iterator[tuple[int, dict[str, Any]]]:
    for loot_list, (kind, place) in LOOT_LIST_PLACES.items():
        for entry in rules.loot.loot_lists.get(loot_list, []):
            if entry.item:
                yield entry.item, {"kind": kind, "place": place + checked, "rarities": entry.rarities}


def _runes_on_weapons(rules: GameRules, ids: dict[int, dict[str, Any]]) -> Iterator[tuple[int, dict[str, Any]]]:
    runes = {guid: set(actions) for guid, actions in rules.loot.actions_of_rune.items() if rules.loot.items[guid].groups & set(RUNE_GROUPS.values())}
    for weapon, selections in rules.loot.selections_of_weapon.items():
        actions = set().union(*(rules.loot.actions_of_selection.get(selection, set()) for selection in selections))
        if weapon in ids:
            for rune, rune_actions in runes.items():
                if rune_actions & actions:
                    yield rune, {"kind": WEAPON, "place": ids[weapon]["display_name"]}


def _shop_stock(rules: GameRules, ids: dict[int, dict[str, Any]], activity_names: dict[int, str]) -> Iterator[tuple[int, dict[str, Any]]]:
    stocks: dict[str, dict[int, list[LootEntry]]] = {}
    for merchant, level, director in _shops(rules, activity_names):
        if stock := list(_stock_entries(rules, rules.loot.stock_of_director.get(director))):
            stocks.setdefault(merchant, {})[level] = stock
    for guid, item in rules.loot.items.items():
        if guid not in ids:
            continue
        item_tier = _tier(rules, item)
        for merchant, levels in stocks.items():
            found = [(level, _rarities(stock, guid, item, item_tier)) for level, stock in sorted(levels.items())]
            for first, last, rarities in _runs(found):
                yield guid, {"kind": SHOP, "place": merchant, "level": first, "last_level": last, "rarities": rarities}


def _stock_entries(rules: GameRules, table: int | None) -> Iterator[LootEntry]:
    if (stock := rules.loot.stock_tables.get(table)) is None:
        return
    for loot_list in stock.loot_lists:
        yield from rules.loot.loot_lists.get(loot_list, [])
    for item in stock.items:
        yield LootEntry(item, None, None, ANY_RARITY)
    for other in stock.tables:
        yield from _stock_entries(rules, other)


def _tier(rules: GameRules, item: LootItem) -> int:
    return int(value_at_level(rules.curves[TIER], item.drop_level))


def _rarities(entries: Iterable[LootEntry], guid: int, item: LootItem, item_tier: int) -> int:
    found = 0
    for entry in entries:
        is_in_group = item.is_random_loot and entry.group in item.groups and (entry.tiers is None or entry.tiers[0] <= item_tier <= entry.tiers[1])
        if entry.item == guid or is_in_group:
            found |= entry.rarities
    return found


def _runs(found: list[tuple[int, int]]) -> list[tuple[int, int | None, int]]:
    """The shop levels that follow each other with the same rarities. A run that reaches the last stock has no end."""
    runs: list[list[int]] = []
    previous = 0
    for level, rarities in found:
        if rarities and rarities == previous:
            runs[-1][1] = level
        elif rarities:
            runs.append([level, level, rarities])
        previous = rarities
    newest = found[-1][0]
    return [(first, None if last == newest else last, rarities) for first, last, rarities in runs]


def _random_loot(rules: GameRules, ids: dict[int, dict[str, Any]]) -> Iterator[tuple[int, dict[str, Any]]]:
    shop_lists = {loot_list for stock in rules.loot.stock_tables.values() for loot_list in stock.loot_lists}
    entries = {entry for guid, found in rules.loot.loot_lists.items() if guid not in shop_lists for entry in found if entry.group}
    for guid, item in rules.loot.items.items():
        if guid in ids and item.is_random_loot and (rarities := _rarities(entries, guid, item, _tier(rules, item)) & ~NEVER_RANDOM):
            level = int(value_at_level(rules.curves[ITEM_LEVEL], item.drop_level))
            yield guid, {"kind": LOOT, "place": "", "level": level, "rarities": rarities}


class ItemSources:
    """The sources of every item, next to what the player has and how far the shops are."""

    def __init__(self, rows: dict[str, list[dict[str, Any]]] | None = None, cards: Iterable[dict[str, Any]] = (), merchant_places: dict[str, str] | None = None) -> None:
        self._rows = rows or {}
        self._held: Counter[str] = Counter()
        self.shop_levels: dict[str, int] = {}
        self.merchant_places = merchant_places or {}
        for card in cards:
            if tier(card) == HAVE:
                self._held[card["catalogueId"]] += card["quantity"]
            if card.get("shopLevel") is not None:
                self.shop_levels[card["merchant"]] = card["shopLevel"]

    def best(self, item_id: str | None, rarity: str = "any") -> dict[str, Any] | None:
        """The best source of this rarity. Without one, a shop that has another rarity."""
        rows = [self._with_held(row) for row in self._rows.get(item_id or "", []) if self._is_still_there(row)]
        wanted = RARITY_FLAGS.get(rarity, ANY_RARITY)
        fitting = [row for row in rows if row["rarities"] & wanted]
        return min(fitting or [row for row in rows if row["kind"] == SHOP], key=_rank, default=None)

    def line(self, item_id: str | None, rarity: str = "any") -> str:
        row = self.best(item_id, rarity)
        if row is None:
            return NOT_KNOWN if self._rows else NOT_READ_YET
        if row["kind"] == TRADE:
            return trade_line(row["place"], row["price"], self.merchant_places.get(row["place"]))
        if row["kind"] == WEAPON:
            return f"Comes with {_some([other['place'] for other in self._rows[item_id] if other['kind'] == WEAPON])}."
        if row["kind"] == LOOT:
            return f"Random loot, item level {row['level']} and up."
        only = "" if row["rarities"] & RARITY_FLAGS.get(rarity, ANY_RARITY) else f", {_rarity_names(row['rarities'])} only"
        if row["kind"] == SHOP:
            return f"{_merchant_name(row['place'])} can have it in stock{_at_levels(row)}{only}."
        return f"{row['place']}{only}."

    def _with_held(self, row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "price": [{**cost, "held": self._held[cost["item"]]} for cost in row["price"]]} if row["price"] else row

    def _is_still_there(self, row: dict[str, Any]) -> bool:
        """A shop sells the stock of its own level, so stock of a lower level does not come back."""
        return row["kind"] != SHOP or row["last_level"] is None or self.shop_levels.get(row["place"], 0) <= row["last_level"]


def can_pay(price: Iterable[dict[str, Any]]) -> bool:
    return all(cost["held"] >= cost["count"] for cost in price)


def trade_line(merchant: str, price: list[dict[str, Any]], place: str | None = None) -> str:
    costs = " and ".join(f"{cost['count']} {cost['name']}" for cost in price)
    held = str(price[0]["held"]) if len(price) == 1 else " and ".join(f"{cost['held']} {cost['name']}" for cost in price)
    return " ".join(filter(None, (f"{merchant} trades it for {costs}. You have {held}.", place)))


def _rank(row: dict[str, Any]) -> tuple[Any, ...]:
    is_unpaid = row["kind"] == TRADE and not can_pay(row["price"])
    return KINDS.index(row["kind"]), is_unpaid, row["place"] == SENESCHAL, row["level"] or 0, row["rarities"], row["place"]


def _merchant_name(merchant: str) -> str:
    return f"The {merchant}" if merchant == SENESCHAL else merchant


def _at_levels(row: dict[str, Any]) -> str:
    first, last = row["level"], row["last_level"]
    if last is None:
        return f" from shop level {first}" if first > 1 or (first == 1 and row["place"] != SENESCHAL) else ""
    if first == last:
        return f" at shop level {first}"
    return f" at shop levels {first} {'and' if last == first + 1 else 'to'} {last}"


def _rarity_names(rarities: int) -> str:
    return " and ".join(name for name, flag in RARITY_FLAGS.items() if rarities & flag)


def _some(names: Iterable[str]) -> str:
    found = sorted(set(names))
    return " and ".join(found) if len(found) < 3 else f"{found[0]}, {found[1]} and {len(found) - 2} more"
