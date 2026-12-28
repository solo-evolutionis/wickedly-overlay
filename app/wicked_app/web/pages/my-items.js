import { HAVE, adviceFor, countText, itemRow, itemTile, panelHost } from "../card.js";
import { el, emptyState, markCurrent, searchBox, sideButton } from "../dom.js";
import { isNew, store } from "../store.js";

const PLACES = [
  ["", "Everything", () => true],
  ["new", "New", isNew],
  ["build", "For your build", (card) => Boolean(adviceFor(card))],
  ["equipped", "Equipped", (card) => card.place === "equipped"],
  ["bag", "Bag", (card) => card.place === "bag"],
  ["stash", "Chests", (card) => card.place === "stash"],
  ["quest", "Realm items", (card) => card.place === "quest"],
];
const byName = (left, right) => left.name.localeCompare(right.name);
const byRoll = (left, right) => (right.roll ?? -1) - (left.roll ?? -1) || byName(left, right);

export function renderMyItems(main, wanted) {
  const mine = store.items.filter((card) => HAVE.has(card.place));
  const panel = panelHost();
  const list = el("div", {});
  const heading = el("h1", {});
  let words = "";
  let place = PLACES.find(([id]) => id === wanted) ?? PLACES[0];

  const tiles = (cards) => el("div", { class: "tiles" }, cards.sort(byName).map((card) => itemTile(card, panel.showCard)));
  const rows = (cards) => el("div", { class: "rows" }, cards.sort(byRoll).map((card) => itemRow(card, panel.showCard)));
  const show = () => {
    const [, title, matches] = place;
    const cards = mine.filter((card) => matches(card) && searchText(card).includes(words));
    const groups = [
      ["For your build", cards.filter(adviceFor), rows],
      ["Enchanted", cards.filter((card) => card.effects.length), rows],
      ["Equipped", cards.filter((card) => !card.effects.length && card.place === "equipped"), tiles],
      ["Gear", cards.filter((card) => !card.effects.length && card.place !== "equipped" && card.gear), tiles],
      ["Supplies and other items", cards.filter((card) => !card.effects.length && card.place !== "equipped" && !card.gear), tiles],
    ]
      .map(([name, found, build], index) => [name, index ? found.filter((card) => !adviceFor(card)) : found, build])
      .filter(([, found]) => found.length);
    heading.textContent = title === "Everything" ? `You own ${countText(cards)}` : `${title}: ${countText(cards)}`;
    list.replaceChildren(
      ...(groups.length
        ? groups.map(([name, found, build]) => el("section", { class: "group" }, el("h2", {}, name), build(found)))
        : [emptyState("Nothing found", words ? "No item here has that name, type or enchantment." : "Your save has no items here.")]),
    );
    const [first] = groups;
    if (first) panel.showCard(first[1][0]);
    else panel.clear();
  };

  const side = el("nav", { class: "side", "aria-label": "Places" }, el("h2", {}, "Where it is"));
  for (const entry of PLACES) {
    const count = mine.filter(entry[2]).length;
    if (entry[0] === "build" && !store.builds.advice) continue;
    if (entry[0] === "new" && !count && entry !== place) continue;
    const button = sideButton({
      title: entry[1],
      count,
      dim: !count,
      onclick: () => {
        place = entry;
        history.replaceState(null, "", entry[0] ? `#items/${entry[0]}` : "#items");
        markCurrent(side, button);
        show();
        list.parentElement.scrollTop = 0;
      },
    });
    side.append(button);
    if (entry === place) markCurrent(side, button);
  }
  const search = searchBox("Search name, type or enchantment", (value) => {
    words = value;
    show();
  });
  main.replaceChildren(side, el("section", { class: "work" }, heading, el("div", { class: "filters" }, search), list), panel.host);
  show();
}

export const searchText = (card) => [card.name, card.type, card.rarity, ...card.effects.map((effect) => effect.text)].join(" ").toLowerCase();
