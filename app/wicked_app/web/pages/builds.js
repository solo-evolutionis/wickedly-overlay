import { cardOf, effectIcon, itemRow, loudness, nextSteps, panelHost, partSlot, placeLine, slot, verdict, wantedClass } from "../card.js";
import { el, emptyState, markCurrent, plural, sideButton } from "../dom.js";
import { post, request, store } from "../store.js";
import { refreshHeader, tell } from "../main.js";
import { showDonorFinder } from "./donor-finder.js";
import { showEditor } from "./build-editor.js";

const STATUS = { done: "On this item", have: "You have it", get: "Get it now", later: "Later", missing: "Missing", comes: "Comes with this item" };

export function renderBuilds(main, wanted) {
  const panel = panelHost();
  const work = el("section", { class: "work" });
  const side = el("nav", { class: "side", "aria-label": "Builds" });
  let current = null;
  let create = null;

  const open = (button, show) => {
    markCurrent(side, button);
    panel.clear();
    work.scrollTop = 0;
    show();
  };
  const apply = (payload) => {
    store.builds = payload;
    refreshHeader();
    draw();
  };
  const edit = (build) => showEditor(work, panel, build, { onsave: async (draft) => { apply(await post("/api/builds", draft)); tell(`${draft.name} is saved.`); }, oncancel: draw });
  const remove = async (build) => {
    if (!confirm(`Delete the build "${build.name}"? This cannot be undone.`)) return;
    try {
      apply(await request(`/api/builds/${build.id}`, { method: "DELETE" }));
    } catch (error) {
      tell(`The build was not deleted. ${error.message}`, true);
    }
  };
  const use = async (build) => {
    try {
      apply(await post(`/api/builds/${build.id}/activate`));
    } catch (error) {
      tell(`The build could not be opened. ${error.message}`, true);
    }
  };

  const draw = () => {
    const { builds, advice, classes } = store.builds;
    const buttons = builds.map((build) =>
      sideButton({
        title: build.name,
        detail: build.active ? `In use, ${advice.done} of ${advice.total} ready` : plural(build.pieces.length, "item"),
        onclick: () => use(build),
      }),
    );
    create = sideButton({ title: "New build", detail: "Choose items and enchantments", onclick: () => open(create, () => edit(null)) });
    const donors = sideButton({ title: "Find a donor", detail: "Pick an enchantment, see who has it", onclick: () => open(donors, () => showDonorFinder(work, panel)) });
    const classButton = sideButton({ title: "Classes", detail: "Your points, traits and runes", onclick: () => open(classButton, () => showClasses(work, classes)) });
    side.replaceChildren(el("h2", {}, "Your builds"), ...buttons, create, el("h2", {}, "Tools"), donors, classButton);
    const active = builds.findIndex((build) => build.active);
    current = builds[active];
    if (current) open(buttons[active], () => showNeeds(work, panel, current, advice, { edit, remove }));
    else {
      open(null, () =>
        work.replaceChildren(
          el("h1", {}, "What are you building?"),
          emptyState("No build yet", "Make a build, and the app tells you what to buy, trade, keep and use as a donor.", el("button", { type: "button", class: "button", onclick: () => create.click() }, "New build")),
        ),
      );
    }
  };

  main.replaceChildren(side, work, panel.host);
  draw();
  if (wanted === "new") create.click();
}

function showNeeds(work, panel, build, advice, { edit, remove }) {
  const { need, held } = advice.embers;
  const emberText = need ? `Moving enchantments destroys ${plural(need, "donor item")} and uses ${plural(need, "Essence Ember")}. You have ${held}. Players report bugs with this, so try it on a cheap item first.` : "";
  work.replaceChildren(
    el("h1", {}, `${build.name}: ${advice.done} of ${advice.total} ready`),
    ...nextSteps(advice, panel.showCard),
    emberText && el("p", { class: "lead" }, emberText),
    el(
      "div",
      { class: "actions" },
      el("button", { type: "button", class: "button", onclick: () => edit(build) }, "Change build"),
      el("button", { type: "button", class: "link", onclick: () => remove(build) }, "Delete build"),
    ),
    ...advice.pieces.map((piece) => pieceNeeds(piece, panel)),
    advice.anyItem.length ? el("p", { class: "group group-note" }, `The build names no ${new Intl.ListFormat("en-GB", { type: "disjunction" }).format(new Set(advice.anyItem))}, so any will do.`) : "",
    build.traits.length ? traitNeeds(build.traits) : "",
    advice.traitWeapons.length ? traitWeapons(advice.traitWeapons, panel) : "",
    ...(build.pieces.length ? [] : [emptyState("This build is empty", "Add the items of your build.", el("button", { type: "button", class: "button", onclick: () => edit(build) }, "Add items"))]),
  );
  const first = advice.pieces.map((piece) => cardOf(piece.base.cardId)).find(Boolean);
  if (first) panel.showCard(first);
}

function pieceHead(piece, panel) {
  const card = cardOf(piece.base.cardId);
  const [word] = card ? verdict(card) : ["Not yours yet"];
  const content = [
    card ? slot(card) : partSlot(piece),
    el("span", { class: "item-text" }, el("span", { class: "item-name" }, card?.name ?? piece.name), el("span", { class: "item-kind" }, [piece.slot, card && placeLine(card)].filter(Boolean).join(". "))),
    el("span", { class: `verdict ${card ? loudness(word) : "is-quiet"}` }, word, el("small", {}, piece.done === piece.total ? "Ready" : `${piece.done} of ${piece.total} ready`)),
  ];
  const row = card
    ? el("button", { type: "button", class: `item-row rarity-${card.rarity}${wantedClass(card)}`, "data-card": card.key, onclick: (event) => panel.showCard(card, event.currentTarget) }, content)
    : el("div", { class: `item-row is-away rarity-${piece.rarity}` }, content);
  return el("h2", {}, row);
}

function partRow(need, next, panel) {
  const card = cardOf(need.cardId);
  const isItself = card !== undefined && card.name === need.name;
  const note = next?.status === need.status && next.note === need.note ? "" : need.note; // parts with one reason show it once
  const text = [need.label ? effectIcon(need) : partSlot(need, "slot-small"), el("span", { class: "part-text" }, need.label ?? need.name, need.does && el("small", {}, need.does)), el("strong", {}, STATUS[need.status])];
  return el(
    "li",
    { class: `need is-${need.status}` },
    isItself ? el("button", { type: "button", class: "part-line", "data-card": card.key, onclick: (event) => panel.showCard(card, event.currentTarget) }, text) : el("div", { class: "part-line" }, text),
    note && el("p", { class: "group-note" }, note),
    card && !isItself ? itemRow(card, panel.showCard) : null,
    need.others?.length
      ? el("details", { class: "later" }, el("summary", {}, plural(need.others.length, "other donor")), el("div", { class: "rows" }, need.others.map(cardOf).filter(Boolean).map((card) => itemRow(card, panel.showCard))))
      : null,
  );
}

function partGroup(title, needs, note, panel, warning = "") {
  if (!needs.length && !note) return null;
  return el(
    "div",
    { class: "parts-of-item" },
    el("h3", {}, title),
    warning && el("p", { class: "group-note is-warning" }, warning),
    needs.length > 0 && el("ul", { class: "needs" }, needs.map((need, index) => partRow(need, needs[index + 1], panel))),
    note && el("p", { class: "group-note" }, note),
  );
}

function pieceNeeds(piece, panel) {
  const rows = (ids) => ids.map(cardOf).filter(Boolean).map((card) => itemRow(card, panel.showCard));
  const wear = rows(piece.wear.map(({ cardId }) => cardId));
  const better = rows(piece.better);
  return el(
    "section",
    { class: "group build-piece" },
    pieceHead(piece, panel),
    el(
      "div",
      { class: "piece-parts" },
      piece.base.note && el("p", { class: "group-note" }, piece.base.note),
      partGroup(piece.gemSlots === null ? "Gems" : `Gems, ${plural(piece.gemSlots, "slot")}`, piece.gems, piece.gemsNote, panel, piece.makeRoom),
      partGroup("Enchantments", piece.effects, piece.effectsNote, panel),
      partGroup("Runes", piece.runes, piece.runesNote, panel),
      wear.length ? el("div", { class: "better" }, el("h3", {}, "Wear this until then"), el("div", { class: "rows" }, wear)) : null,
      better.length ? el("div", { class: "better" }, el("h3", {}, "Better copy for sale"), el("div", { class: "rows" }, better)) : null,
    ),
  );
}

function unlockRow(entry, points, source = "") {
  const cost = entry.cost <= points ? `${entry.cost} points, you can pay` : `${entry.cost} points`;
  return el("li", { class: entry.unlocked ? "" : "is-locked" }, el("span", {}, entry.name || "Unnamed"), el("span", {}, `${source}${entry.unlocked ? "Unlocked" : cost}`));
}

function traitNeeds(traits) {
  const rows = traits.map((trait) => {
    const source = store.builds.classes.find((entry) => entry.traits.some(({ id }) => id === trait.id));
    if (!source) return el("li", { class: "is-locked" }, el("span", {}, trait.name), el("span", {}, "Not in this version of the game"));
    return unlockRow(source.traits.find(({ id }) => id === trait.id), source.points, `${source.name}: `);
  });
  return el("section", { class: "group" }, el("h2", {}, "Traits"), el("ul", { class: "unlocks" }, rows));
}

function traitWeapons(entries, panel) {
  const row = ({ traits, points, cost, weapon, ...entry }) => {
    const card = cardOf(weapon?.cardId);
    const text = [
      weapon && partSlot({ ...weapon, rarity: card?.rarity }, "slot-small"),
      el("span", { class: "part-text" }, weapon ? weapon.name : "No weapon known.", weapon && el("small", {}, weapon.where)),
      el("span", { class: "part-text is-right" }, entry.class, el("small", {}, `${traits.join(", ")}: ${points} of ${cost} points`)),
    ];
    return el("li", { class: "need" }, card ? el("button", { type: "button", class: "part-line", "data-card": card.key, onclick: (event) => panel.showCard(card, event.currentTarget) }, text) : el("div", { class: "part-line" }, text));
  };
  return el("section", { class: "group" }, el("h2", {}, "Weapons that earn your traits"), el("p", { class: "group-note" }, "The weapon in your hand decides which class gets the points."), el("ul", { class: "needs" }, entries.map(row)));
}

function showClasses(work, classes) {
  if (!classes.length) {
    work.replaceChildren(el("h1", {}, "Classes"), emptyState("Read the game again", "The app does not know the classes yet. Open Settings and read the game.", el("a", { class: "button", href: "#settings" }, "Open Settings")));
    return;
  }
  const active = classes.filter((entry) => entry.earned).sort((left, right) => right.earned - left.earned);
  const unlocks = (title, entries, points) =>
    el(
      "div",
      {},
      el("h3", {}, title),
      el("ul", { class: "unlocks" }, entries.map((entry) => unlockRow(entry, points))),
    );
  const block = (entry) =>
    el(
      "div",
      { class: "class-block" },
      el("p", { class: "lead" }, `${entry.points} points to spend, ${entry.earned} earned.`),
      unlocks("Traits", entry.traits, entry.points),
      entry.runes.length ? unlocks("Runes", entry.runes, entry.points) : null,
    );
  work.replaceChildren(
    el("h1", {}, active.length ? "Classes you have points in" : "You have no class points yet"),
    ...active.map((entry) => el("section", { class: "group" }, el("h2", {}, entry.name), block(entry))),
    ...classes.filter((entry) => !entry.earned).map((entry) => el("details", { class: "later" }, el("summary", {}, entry.name), block(entry))),
  );
}
