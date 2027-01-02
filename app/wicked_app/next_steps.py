from __future__ import annotations

from typing import Any, Iterable, Iterator, NamedTuple

from .donors import has_rarity
from .equipment import HAVE, NOW, tier
from .item_sources import LOOT, PLACE, SHOP, START, TRADE, ItemSources, can_pay, trade_line


MOST_STEPS = 3
PLACES = {"bag": "It is in your bag.", "stash": "It is in a chest in your realm.", "quest": "It is with your realm items."}
# In the order in which the player sees them. First what is possible now, then what is one clear action away, then luck.
WEAR, GEM, BUY, PAID_TRADE, UNLOCK, UNPAID_TRADE, KNOWN_STOCK, POINTS, FIND, SHOP_LEVEL, LUCK = range(11)


class Step(NamedTuple):
    order: int
    action: str
    name: str
    where: str
    card: dict[str, Any] | None = None
    goal: str = ""  # steps with one goal are one step, such as the same shop level for two gems


def next_steps(
    pieces: list[dict[str, Any]], shown: list[dict[str, Any]], traits: list[dict[str, Any]], cards: Iterable[dict[str, Any]], sources: ItemSources
) -> list[dict[str, Any]]:
    """The few things to do first for the build. The pages and the list over the game only show them."""
    by_id = {card["id"]: card for card in cards}
    found: list[tuple[tuple[int, bool], Step, str, str]] = []  # the last one is the mark of the step
    for piece, needs in zip(pieces, shown):
        base = by_id.get(needs["base"]["cardId"])
        is_owned = needs["base"]["status"] == "done"
        found += [((step.order, False), step, needs["name"], "wear") for step in _base_steps(piece, needs["base"], base, sources)]
        for needs_of_kind, steps_of, is_ready, mark in (
            (needs["effects"], _effect_steps, is_owned, "donor"),
            (needs["gems"], _gem_steps, is_owned, "part"),
            (needs["runes"], _rune_steps, is_owned, "part"),
        ):
            for need in needs_of_kind:
                for step in steps_of(need, by_id.get(need.get("cardId")), sources):
                    if is_ready or step.order != GEM:  # without the item, the gem has no place to go
                        if needs_of_kind is needs["gems"] and step.order == GEM and needs["makeRoom"]:
                            step = step._replace(where=f"{step.where} {needs['makeRoom']}")
                        is_inside = mark == "part" and step.card is not None and step.card["name"] != need["name"]
                        found.append(((step.order, not is_ready), step, needs["name"], "gem" if is_inside else mark))
    found += [((step.order, True), step, "", "part") for trait in traits for step in _unlock_steps(trait)]

    chosen: dict[str, dict[str, Any]] = {}
    for (order, _waits), step, piece_name, mark in sorted(found, key=lambda entry: _urgency(*entry[0])):
        if order == LUCK and any(other["order"] != LUCK for other in chosen.values()):
            break
        chosen.setdefault(
            step.goal or f"{step.action} {step.name}",
            {
                "order": order,
                "action": step.action,
                "name": step.name,
                "where": step.where,
                "piece": piece_name,
                "mark": mark,
                "cardId": step.card["id"] if step.card else None,
            },
        )
    return [{key: value for key, value in step.items() if key != "order"} for step in list(chosen.values())[:MOST_STEPS]]


def _urgency(order: int, waits: bool) -> tuple[int, bool, int]:
    """A gem for an item that you do not have yet waits behind the other steps that are as close."""
    return (0 if order <= UNLOCK else 2 if order == LUCK else 1), waits, order


def _base_steps(piece: dict[str, Any], need: dict[str, Any], base: dict[str, Any] | None, sources: ItemSources) -> Iterator[Step]:
    if need["status"] == "done":
        if base["place"] != "equipped" and base.get("heroLevel") is None:
            yield Step(WEAR, "Wear", base["name"], PLACES[base["place"]], base)
    elif need["status"] in ("get", "later") and has_rarity(piece, base):
        yield from card_steps(base)
    elif piece.get("catalogueId"):
        yield from _source_steps(piece["catalogueId"], piece["name"], piece["rarity"], sources)


def _effect_steps(need: dict[str, Any], card: dict[str, Any] | None, _sources: ItemSources) -> Iterator[Step]:
    if need.get("isNow"):
        if tier(card) == HAVE:
            yield Step(GEM, "Move", need["label"], f"From {card['name']}, with an Essence Ember. That destroys {card['name']}.", card)
        else:
            yield from card_steps(card, f" Donor for {need['label']}.")


def _gem_steps(need: dict[str, Any], card: dict[str, Any] | None, sources: ItemSources) -> Iterator[Step]:
    if need["status"] == "missing":
        yield from _source_steps(need["id"], need["name"], "any", sources)
    elif need["status"] == "have":
        is_loose = card["name"] == need["name"]
        yield Step(GEM, "Put in" if is_loose else "Take out", need["name"], "You have it. Eleanor puts it in." if is_loose else need["note"], card)
    elif need["status"] in ("get", "later"):
        yield from card_steps(card, "" if card["name"] == need["name"] else f" It has {need['name']}.")


def _rune_steps(need: dict[str, Any], card: dict[str, Any] | None, sources: ItemSources) -> Iterator[Step]:
    """We do not know if a rune can go from one weapon to another, so a weapon that has the rune is no step."""
    if need.get("unlock"):
        yield from _unlock_steps({"name": need["name"], "unlock": need["unlock"], "note": need["note"]})
    elif card and card["name"] == need["name"] and need["status"] in ("get", "later"):
        yield from card_steps(card)
    elif need["status"] == "missing":
        yield from _source_steps(need["id"], need["name"], "any", sources)


def _unlock_steps(entry: dict[str, Any]) -> Iterator[Step]:
    if unlock := entry.get("unlock"):
        if unlock["points"] >= unlock["cost"]:
            yield Step(UNLOCK, "Unlock", entry["name"], entry["note"])
        else:
            weapon = unlock["weapon"]
            use = f"Use {weapon['name']}. {weapon['where']}" if weapon else "No weapon known."
            yield Step(POINTS, "Earn points", entry["name"], f"{entry['note']} {use}", goal=f"points {unlock['class']}")


def card_steps(card: dict[str, Any], why: str = "") -> Iterator[Step]:
    merchant, place = card.get("merchant"), card["place"]
    if place == "shop":
        yield Step(BUY, "Buy", card["name"], f"{merchant} sells it now.{why}", card)
    elif place == "sold":
        yield Step(BUY, "Buy back", card["name"], f"You sold it.{why}", card)
    elif place == "trade":
        order = PAID_TRADE if tier(card) == NOW else UNPAID_TRADE
        yield Step(order, "Trade", card["name"], trade_line(merchant, card["price"], card.get("merchantPlace")) + why, card)
    elif place == "reward" and (activity := card.get("activity")):
        area = f" in {activity['area']}" if activity["area"] else ""
        yield Step(KNOWN_STOCK, "Earn", card["name"], f"Reward for the {activity['kind']} {activity['name']}{area}.{why}", card)
    elif place == "later" and card["stockLevel"] > card["shopLevel"]:
        level = f"shop level {card['stockLevel']}"
        where = f"{merchant} sells it at {level}. The shop is level {card['shopLevel']}.{why}"
        yield Step(KNOWN_STOCK, f"Get {level}", card["name"], where, card, f"{merchant} {level}")


def _source_steps(item_id: str, name: str, rarity: str, sources: ItemSources) -> Iterator[Step]:
    source, line = sources.best(item_id, rarity), sources.line(item_id, rarity)
    if source is None or line.endswith(" only."):  # another rarity is no step for the build
        return
    if source["kind"] == TRADE:
        missing = [cost for cost in source["price"] if cost["held"] < cost["count"]]
        places = [f" {cost['name']}: {sources.line(cost['item'])}" for cost in missing if (found := sources.best(cost["item"])) and found["kind"] == PLACE]
        # The app knows this trade from the game and not from the save, so the merchant may not offer it yet.
        where = f"{line} Your save does not show this trade yet." if can_pay(source["price"]) else line + "".join(places)
        yield Step(UNPAID_TRADE, "Trade", name, where)
    elif source["kind"] == PLACE:
        yield Step(FIND, "Find", name, line)
    elif source["kind"] == SHOP:
        merchant, now = source["place"], sources.shop_levels.get(source["place"])
        if now is not None and source["level"] > now:
            level = f"shop level {source['level']}"
            yield Step(SHOP_LEVEL, f"Get {level}", name, f"{line} The shop is level {now}.", goal=f"{merchant} {level}")
        else:
            yield Step(LUCK, "Look for", name, line)
    elif source["kind"] in (LOOT, START):
        yield Step(LUCK, "Look for", name, line)
