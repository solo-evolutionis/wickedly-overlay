import { HAVE, NOW, itemRow } from "../card.js";
import { el, emptyState, picker, searchBox } from "../dom.js";
import { store } from "../store.js";

const isForNow = (card) => NOW.has(card.place) && card.affordable !== false;
const score = (card, key) => card.effects.find((effect) => effect.key === key)?.score ?? -1;

export function showDonorFinder(work, panel) {
  const all = Object.entries(store.builds.donors)
    .map(([key, cardKeys]) => {
      const cards = store.items.filter((card) => cardKeys.includes(card.key));
      return { key, label: cards[0]?.effects.find((effect) => effect.key === key).label, cards };
    })
    .filter(({ cards }) => cards.length)
    .sort((left, right) => left.label.localeCompare(right.label));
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
    el("p", { class: "lead" }, "Moving an enchantment destroys the donor item and uses one Essence Ember. Players report bugs with this, so try it on a cheap item first. The new item must have the same rarity, and the enchantment must fit its type. Not in this list: legendaries, rings, what you wear, what a build of yours can use, and plagued enchantments."),
    el(
      "div",
      { class: "filters" },
      searchBox("Search enchantments", (value) => { filters.words = value; draw(); }),
      picker("Rarity", [["", "All"], ["magical", "Magical"], ["plagued", "Plagued"]], (value) => { filters.rarity = value; draw(); }),
    ),
    results,
    list,
  );
  draw();
}

function countHave(cards) {
  const have = cards.filter((card) => HAVE.has(card.place)).length;
  const now = cards.filter(isForNow).length;
  return [have && `You have ${have}`, now && `${now} in shops`, cards.length - have - now && `${cards.length - have - now} later`].filter(Boolean).join(", ");
}

function donorGroups(effect, panel) {
  const cards = [...effect.cards].sort((left, right) => score(right, effect.key) - score(left, effect.key));
  return [
    ["You have", cards.filter((card) => HAVE.has(card.place))],
    ["You can get now", cards.filter(isForNow)],
    ["Later or as a reward", cards.filter((card) => !HAVE.has(card.place) && !isForNow(card))],
  ]
    .filter(([, found]) => found.length)
    .map(([title, found]) =>
      el("section", { class: "group" }, el("h2", {}, `${effect.label}: ${title.toLowerCase()}`), el("div", { class: "rows" }, found.map((card) => itemRow(card, panel.showCard)))),
    );
}
