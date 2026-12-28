import { HAVE, NOW, itemRow } from "../card.js";
import { el, emptyState, picker, searchBox } from "../dom.js";
import { store } from "../store.js";

const score = (card, key) => card.effects.find((effect) => effect.key === key)?.score ?? -1;

export function showDonorFinder(work, panel) {
  const effects = new Map();
  for (const card of store.items) {
    if (!card.slot || card.slot === "ring") continue;
    for (const effect of card.effects) {
      if (effect.bad || !effect.readable) continue;
      const known = effects.get(effect.key) ?? { key: effect.key, label: effect.label, cards: [] };
      if (!known.cards.includes(card)) known.cards.push(card);
      effects.set(effect.key, known);
    }
  }
  const all = [...effects.values()].sort((left, right) => left.label.localeCompare(right.label));
  const filters = { words: "", rarity: "" };
  const list = el("div", { class: "choices", role: "group", "aria-label": "Enchantments" });
  const results = el("div", {});
  let chosen = null;

  const draw = () => {
    const shown = all
      .map((effect) => ({ ...effect, cards: effect.cards.filter((card) => !filters.rarity || card.rarity === filters.rarity) }))
      .filter((effect) => effect.cards.length && effect.key.includes(filters.words));
    if (!shown.some((effect) => effect.key === chosen)) chosen = null;
    list.replaceChildren(
      ...shown.map((effect) =>
        el(
          "button",
          { type: "button", class: "choice", "aria-pressed": String(effect.key === chosen), onclick: () => { chosen = effect.key; draw(); } },
          effect.label,
          el("small", {}, countHave(effect.cards)),
        ),
      ),
    );
    if (!shown.length) list.replaceChildren(emptyState("Nothing found", "No item you own or can get has that enchantment. Change the search or the filter."));
    const picked = shown.find((effect) => effect.key === chosen);
    results.replaceChildren(...(picked ? donorGroups(picked, panel) : []));
  };
  work.replaceChildren(
    el("h1", {}, "Which item can give this enchantment?"),
    el("p", { class: "lead" }, "Moving an enchantment destroys the donor item and uses one Essence Ember. The new item must have the same rarity, and the enchantment must fit its type. Rings cannot be donors."),
    el(
      "div",
      { class: "filters" },
      searchBox("Search enchantments", (value) => { filters.words = value; draw(); }),
      picker("Rarity", [["", "All"], ["magical", "Magical"], ["plagued", "Plagued"], ["legendary", "Legendary"]], (value) => { filters.rarity = value; draw(); }),
    ),
    results,
    list,
  );
  draw();
}

function countHave(cards) {
  const have = cards.filter((card) => HAVE.has(card.place)).length;
  const now = cards.filter((card) => NOW.has(card.place)).length;
  return [have && `You have ${have}`, now && `${now} in shops`, cards.length - have - now && `${cards.length - have - now} later`].filter(Boolean).join(", ");
}

function donorGroups(effect, panel) {
  const cards = [...effect.cards].sort((left, right) => score(right, effect.key) - score(left, effect.key));
  return [
    ["You have", cards.filter((card) => HAVE.has(card.place))],
    ["You can get now", cards.filter((card) => NOW.has(card.place))],
    ["Later or as a reward", cards.filter((card) => !HAVE.has(card.place) && !NOW.has(card.place))],
  ]
    .filter(([, found]) => found.length)
    .map(([title, found]) =>
      el("section", { class: "group" }, el("h2", {}, `${effect.label}: ${title.toLowerCase()}`), el("div", { class: "rows" }, found.map((card) => itemRow(card, panel.showCard)))),
    );
}
