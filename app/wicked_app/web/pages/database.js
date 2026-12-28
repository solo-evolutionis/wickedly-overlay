import { itemPanel, itemRow, panelHost, slot } from "../card.js";
import { el, emptyState, markCurrent, searchBox, sideButton } from "../dom.js";
import { loadLookup, store } from "../store.js";

const PAGE_SIZE = 60;
const GROUPS = [
  ["Gear", { weapons: "Weapons", shields: "Shields", quivers: "Bows", armor: "Armour", rings: "Rings" }],
  ["Upgrades", { gems: "Gems", runes: "Runes", embers: "Embers", components: "Components" }],
  ["Supplies", { food: "Food", "quick-items": "Quick items", "throwable-items": "Throwables", resources: "Resources", ingredients: "Ingredients", fuels: "Fuel", tools: "Tools" }],
  ["Other", { recipes: "Recipes", "house-items": "House items", keys: "Keys", "quest-items": "Quest items", "other-items": "Other items" }],
];
const EFFECTS = { Enchantment: "Enchantments", Trait: "Traits", "Gem effect": "Gem effects" };

export async function renderDatabase(main, wanted) {
  const panel = panelHost();
  const rows = el("div", { class: "rows" });
  const heading = el("h1", {}, "Look up anything");
  const more = el("button", { type: "button", class: "button more", onclick: () => { limit += PAGE_SIZE; draw(true); } }, "Show more");
  const side = el("nav", { class: "side", "aria-label": "Categories" });
  const search = searchBox("Search names and descriptions", (value) => { words = value; limit = PAGE_SIZE; draw(); });
  main.replaceChildren(side, el("section", { class: "work" }, heading, el("div", { class: "filters" }, search), rows, more), panel.host);
  let words = "";
  let limit = PAGE_SIZE;
  let current = null;
  rows.replaceChildren(el("p", { class: "loading" }, "Loading"));
  more.hidden = true;

  let lookup;
  try {
    lookup = await loadLookup();
  } catch (error) {
    rows.replaceChildren(emptyState("The database could not load", error.message));
    return;
  }
  if (!lookup.items.length) {
    rows.replaceChildren(emptyState("Read the game first", "Open Settings and read the installed game.", el("a", { class: "button", href: "#settings" }, "Open Settings")));
    return;
  }

  const draw = (keepPanel = false) => {
    const found = current.entries.filter((entry) => `${entry.name} ${entry.type} ${entry.description ?? ""}`.toLowerCase().includes(words));
    found.sort((left, right) => startsWith(right, words) - startsWith(left, words));
    heading.textContent = `${current.title}: ${found.length}`;
    rows.replaceChildren(...found.slice(0, limit).map((entry) => entryRow(entry, panel)));
    if (!found.length) rows.replaceChildren(emptyState("Nothing found", "Check the spelling, or choose Everything on the left."));
    more.hidden = found.length <= limit;
    if (keepPanel) return;
    if (found.length) panel.show(entryPanel(found[0], panel));
    else panel.clear();
  };
  const add = (id, title, entries) => {
    if (!entries.length) return;
    const view = { id, title, entries };
    const button = sideButton({
      title,
      count: entries.length,
      onclick: () => {
        current = view;
        limit = PAGE_SIZE;
        markCurrent(side, button);
        history.replaceState(null, "", `#database/${id}`);
        draw();
      },
    });
    side.append(button);
    if (id === wanted || !current) {
      current = view;
      markCurrent(side, button);
    }
  };

  add("all", "Everything", [...lookup.items, ...lookup.effects]);
  for (const [title, categories] of GROUPS) {
    side.append(el("h2", {}, title));
    for (const [slug, label] of Object.entries(categories)) add(slug, label, lookup.items.filter((item) => item.category === slug));
  }
  side.append(el("h2", {}, "Effects"));
  for (const [type, label] of Object.entries(EFFECTS)) add(type, label, lookup.effects.filter((effect) => effect.type === type));
  draw();
}

const startsWith = (entry, words) => (words && entry.name.toLowerCase().startsWith(words) ? 1 : 0);
const isEffect = (entry) => Array.isArray(entry.ranges);
const copiesOf = (entry) =>
  store.items.filter((card) => (isEffect(entry) ? card.effects.some((effect) => effect.key === entry.id) : card.catalogueId === entry.id));

function entryRow(entry, panel) {
  return el(
    "button",
    { type: "button", class: "item-row is-small", "data-card": entry.id, onclick: (event) => panel.show(entryPanel(entry, panel), event.currentTarget) },
    isEffect(entry) ? null : slot({ ...entry, rarity: "common" }, "slot-small"),
    el(
      "span",
      { class: "item-text" },
      el("span", { class: "item-name" }, entry.name),
      el("span", { class: "item-kind" }, [entry.type, isEffect(entry) && entry.ranges.length === 1 && entry.ranges[0]].filter(Boolean).join(", ")),
    ),
  );
}

function entryPanel(entry, panel) {
  const copies = copiesOf(entry);
  const groups = [
    ["You have", ["equipped", "bag", "stash", "quest"]],
    ["You can get now", ["shop", "trade", "sold"]],
    ["Later or as a reward", ["later", "reward"]],
  ]
    .map(([title, places]) => [title, copies.filter((card) => places.includes(card.place))])
    .filter(([, cards]) => cards.length);
  const extra = [
    entry.description && el("p", { class: "description" }, entry.description),
    isEffect(entry) && entry.ranges.length > 0 && el("p", { class: "description" }, `Values: ${entry.ranges.join(", ")}`),
    ...groups.map(([title, cards]) =>
      el("section", { class: "group" }, el("h3", {}, `${title}: ${cards.length}`), el("div", { class: "rows" }, cards.slice(0, 8).map((card) => itemRow(card, panel.showCard, card.merchant ?? card.name)))),
    ),
    !groups.length && el("p", { class: "panel-note" }, "You do not have this, and no shop or reward in your save has it."),
  ];
  return itemPanel({ ...entry, rarity: "common", effects: [], gear: false, price: [] }, extra.filter(Boolean));
}
