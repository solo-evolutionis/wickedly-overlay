import { cardOf, itemRow, nextSteps, panelHost } from "../card.js";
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
    ...(build.pieces.length ? [] : [emptyState("This build is empty", "Add the items of your build.", el("button", { type: "button", class: "button", onclick: () => edit(build) }, "Add items"))]),
  );
  const first = advice.pieces.map((piece) => cardOf(piece.base.cardId)).find(Boolean);
  if (first) panel.showCard(first);
}

// Needs that are missing for the same reason share one row, so the reason is there once.
function needRows(needs) {
  const rows = new Map();
  for (const need of needs) {
    const key = need.status === "missing" && !need.others?.length ? need.note : need;
    rows.set(key, [...(rows.get(key) ?? []), need]);
  }
  return [...rows.values()];
}

function pieceNeeds(piece, panel) {
  const row = (id, title = null) => {
    const card = cardOf(id);
    return card ? itemRow(card, panel.showCard, title) : null;
  };
  const needs = [...piece.effects, ...piece.gems, ...piece.runes];
  const wear = piece.wear.map(({ cardId }) => row(cardId)).filter(Boolean);
  const better = piece.better.map((id) => row(id)).filter(Boolean);
  return el(
    "section",
    { class: "group" },
    el("h2", {}, piece.name, el("span", { class: "progress" }, piece.done === piece.total ? "Ready" : `${piece.done} of ${piece.total}`)),
    row(piece.base.cardId),
    piece.base.note && el("p", { class: "group-note" }, piece.base.note),
    needs.length
      ? el(
          "ul",
          { class: "needs" },
          needRows(needs).map((alike) => {
            const [need] = alike;
            const card = need.cardId ? cardOf(need.cardId) : null;
            return el(
              "li",
              { class: `need is-${need.status}` },
              el("div", { class: "need-line" }, el("div", {}, alike.map(({ label, name }) => el("div", {}, label ?? name))), el("strong", {}, STATUS[need.status])),
              need.note && el("p", { class: "group-note" }, need.note),
              card && row(card.id),
              need.others?.length
                ? el("details", { class: "later" }, el("summary", {}, plural(need.others.length, "other donor")), el("div", { class: "rows" }, need.others.map((id) => row(id))))
                : null,
            );
          }),
        )
      : null,
    wear.length ? el("div", { class: "better" }, el("h3", {}, "Wear this until then"), el("div", { class: "rows" }, wear)) : null,
    better.length ? el("div", { class: "better" }, el("h3", {}, "Better copy for sale"), el("div", { class: "rows" }, better)) : null,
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
