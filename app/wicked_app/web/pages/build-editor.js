import { slot } from "../card.js";
import { el, emptyState, picker, plural, searchBox } from "../dom.js";
import { loadLookup, post, store } from "../store.js";

const SLOTS = [
  ["weapon", "Weapon", 2], ["shield", "Shield", 256], ["offhand", "Off-hand", 7168], ["bow", "Bow", 4], ["helmet", "Helmet", 16],
  ["body", "Body armour", 8], ["gloves", "Gloves", 64], ["trousers", "Trousers", 32], ["ring", "Ring", 128],
];
const RARITIES = [["magical", "Magical"], ["plagued", "Plagued"], ["legendary", "Legendary"], ["common", "Common"], ["any", "Any rarity"]];
const SHOWN = 24;
const PLAGUED_DRAWBACK = 2;
const slotInfo = (id) => SLOTS.find(([slotId]) => slotId === id);
const newPiece = (id) => ({ slot: id, catalogueId: null, name: "", image: null, rarity: "magical", effects: [], gems: [], runes: [] });

export async function showEditor(work, panel, build, { onsave, oncancel }) {
  const draft = structuredClone({ name: "", pieces: [], traits: [], ...build });
  work.replaceChildren(el("p", { class: "loading" }, "Loading the item list"));
  const lookup = await loadLookup();
  if (!work.isConnected) return;

  const name = el("input", { type: "text", maxLength: 80, value: draft.name, required: true, oninput: () => { draft.name = name.value; error.textContent = ""; } });
  const list = el("div", {});
  const traits = el("section", { class: "piece" });
  const allTraits = store.builds.classes.flatMap((entry) => entry.traits.map(({ id, name: traitName }) => ({ id, name: traitName, detail: entry.name, part: { id, name: traitName } })));
  const error = el("p", { class: "form-error", role: "alert" });
  const save = el("button", { class: "button", type: "submit" }, "Save build");

  const draw = (focus = null) => {
    list.replaceChildren(...draft.pieces.map((piece, index) => pieceEditor(piece, index)));
    if (!draft.pieces.length) list.replaceChildren(emptyState("No items yet", "Add the items of your build below. You can also start from what you wear now.", fromEquipped));
    traits.replaceChildren(parts(draft, "traits", "build", "Traits", "Traits for your build", allTraits));
    if (focus) form.querySelector(focus)?.focus();
  };
  const fromEquipped = el("button", { type: "button", class: "button", onclick: () => { draft.pieces = equippedPieces(); draw(); } }, "Use what I wear");

  const choose = (title, entries, onpick, hint = "") => {
    const results = el("div", { class: "rows" });
    const count = el("p", { class: "panel-note" });
    const show = (words) => {
      const found = entries.filter((entry) => `${entry.name} ${entry.detail ?? ""}`.toLowerCase().includes(words));
      results.replaceChildren(
        ...found.slice(0, SHOWN).map((entry) =>
          el(
            "button",
            { type: "button", class: "item-row is-small", onclick: () => { onpick(entry); panel.close(); } },
            entry.image === undefined ? null : slot({ ...entry, rarity: "common" }, "slot-small"),
            el("span", { class: "item-text" }, el("span", { class: "item-name" }, entry.name), entry.detail && el("span", { class: "item-kind" }, entry.detail)),
          ),
        ),
      );
      count.textContent = found.length ? (found.length > SHOWN ? `${found.length} found. Type more to see fewer.` : "") : "Nothing found. Check the spelling.";
    };
    const search = searchBox("Search", show);
    panel.show(el("div", { class: "picker" }, el("h2", {}, title), hint && el("p", { class: "panel-note" }, hint), search, results, count), document.activeElement);
    show("");
    search.querySelector("input").focus();
  };

  const parts = (owner, key, id, label, title, entries, hint) =>
    el(
      "div",
      { class: "parts" },
      el("h3", {}, label),
      el(
        "ul",
        {},
        owner[key].map((part, position) =>
          el(
            "li",
            {},
            part.label ?? part.name,
            el("button", { type: "button", class: "remove", "aria-label": `Remove ${part.label ?? part.name}`, onclick: () => { owner[key].splice(position, 1); draw(`#${id}-${key}`); } }, "Remove"),
          ),
        ),
      ),
      el(
        "button",
        { type: "button", class: "link", id: `${id}-${key}`, onclick: () => choose(title, entries.filter((entry) => key !== "traits" || !owner[key].some((part) => part.id === entry.id)), (entry) => { owner[key].push(entry.part); draw(`#${id}-${key}`); }, hint) },
        `Add ${label.toLowerCase().replace(/s$/, "")}`,
      ),
    );

  const pieceEditor = (piece, index) => {
    const [, title, flag] = slotInfo(piece.slot);
    const id = `piece-${index}`;
    const items = lookup.items.filter((item) => item.slot === piece.slot).map((item) => ({ ...item, detail: item.type }));
    const enchantments = lookup.enchantments
      .filter((entry) => entry.fits & flag && (entry.rarity === piece.rarity || (piece.rarity === "plagued" && entry.rarity === "magical")))
      .filter((entry) => !piece.effects.some((effect) => effect.key === entry.key))
      .map((entry) => ({ ...entry, name: entry.label, part: { key: entry.key, label: entry.label } }));
    const pieceParts = (key, label, entries, hint) => parts(piece, key, id, label, `${label} for your ${title.toLowerCase()}`, entries, hint);
    const withPart = (item) => ({ ...item, part: { id: item.id, name: item.name } });
    const rarity = picker("Rarity", RARITIES, (value) => {
      piece.rarity = value;
      piece.effects = [];
      draw(`#${id} select`);
    });
    rarity.querySelector("select").value = piece.rarity;
    const runes = [...new Map(lookup.items.filter((item) => item.category === "runes").map((item) => [item.name, item])).values()];
    return el(
      "section",
      { class: "piece", id },
      el(
        "div",
        { class: "piece-head" },
        slot({ name: title, image: piece.image, rarity: piece.rarity, quantity: 1 }, "slot-piece"),
        el("div", { class: "piece-name" }, el("h2", {}, piece.name || `Any ${title.toLowerCase()}`), el("p", { class: "item-kind" }, title)),
        el("button", { type: "button", class: "link", id: `${id}-item`, onclick: () => choose(`Choose a ${title.toLowerCase()}`, items, (item) => {
          // A legendary has its own enchantments, so those of the old one do not count for the new one.
          if (piece.rarity === "legendary" && piece.catalogueId !== item.id) piece.effects = [];
          Object.assign(piece, { catalogueId: item.id, name: item.name, image: item.image });
          draw(`#${id}-item`);
        }) }, piece.name ? "Change item" : "Choose item"),
        el("button", { type: "button", class: "remove", "aria-label": `Remove ${piece.name || title}`, onclick: () => { draft.pieces.splice(index, 1); draw(); add.querySelector("select").focus(); } }, "Remove"),
      ),
      rarity,
      ["common", "any"].includes(piece.rarity) ? null : pieceParts("effects", "Enchantments", enchantments, piece.slot === "ring" ? "Rings cannot be changed later. The app looks for a ring that already has these." : "Only enchantments that fit this item type are shown."),
      pieceParts("gems", "Gems", lookup.items.filter((item) => item.category === "gems").map(withPart)),
      flag & (2 | 4 | 256 | 7168) ? pieceParts("runes", "Runes", runes.map(withPart)) : null,
    );
  };

  const add = picker("Add an item", [["", "Choose a type"], ...SLOTS.map(([id, title]) => [id, title])], (value) => {
    if (!value) return;
    draft.pieces.push(newPiece(value));
    add.querySelector("select").value = "";
    draw(`#piece-${draft.pieces.length - 1}-item`);
  });
  const form = el(
    "form",
    { class: "editor", novalidate: "" },
    el("label", { class: "field" }, el("span", {}, "Build name"), name),
    list,
    add,
    allTraits.length ? traits : null,
    el("div", { class: "save-bar" }, error, el("div", { class: "actions" }, save, el("button", { type: "button", class: "link", onclick: oncancel }, "Cancel"))),
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!draft.name.trim()) {
      error.textContent = "Give the build a name first.";
      name.focus();
      return;
    }
    save.disabled = true;
    try {
      await onsave(draft);
    } catch (problem) {
      error.textContent = `The build was not saved. ${problem.message}`;
      save.disabled = false;
    }
  });
  const summary = el("div", { role: "status" });
  const fill = (found, notes) => {
    Object.assign(draft, found);
    name.value = draft.name;
    error.textContent = "";
    draw();
    summary.replaceChildren(importSummary(draft, notes));
    summary.scrollIntoView({ block: "center" });
  };
  work.replaceChildren(el("h1", {}, build?.id ? "Change build" : "New build"), summary, ...(build?.id ? [] : [linkForm(fill)]), form);
  draw();
}

function importSummary({ pieces, traits }, notes) {
  const count = (key) => pieces.reduce((sum, piece) => sum + piece[key].length, 0);
  const found = [plural(pieces.length, "item"), plural(count("effects"), "enchantment"), plural(count("gems"), "gem"), plural(count("runes"), "rune"), plural(traits.length, "trait")];
  return el(
    "div",
    { class: "call editor import-summary" },
    el("strong", {}, `Found ${new Intl.ListFormat("en-GB").format(found)}. Check them, then save.`),
    notes.length ? [el("h2", {}, "Left out or not checked"), el("ul", {}, notes.map((note) => el("li", {}, note)))] : el("span", {}, "Everything in the link was recognised."),
  );
}

function linkForm(onfill) {
  const link = el("input", { type: "text", autocomplete: "off", spellcheck: "false", required: true });
  const read = el("button", { class: "button", type: "submit" }, "Fill in the build");
  const error = el("p", { class: "form-error", role: "alert" });
  const form = el(
    "form",
    { class: "editor link-form", novalidate: "" },
    el(
      "p",
      { class: "lead" },
      "Find a build on ",
      el("a", { href: "https://nomuffinsforthewicked.com/builds", target: "_blank", rel: "noreferrer" }, "No Muffins for the Wicked"),
      ". Choose Open in planner, then Copy build link.",
    ),
    el("label", { class: "field" }, el("span", {}, "Paste a No Muffins planner link"), link),
    read,
    error,
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    read.disabled = true;
    error.textContent = "";
    try {
      const { build, notes } = await post("/api/builds/planner-link", { link: link.value });
      onfill(build, notes);
    } catch (problem) {
      error.textContent = problem.message;
    }
    read.disabled = false;
  });
  return form;
}

function equippedPieces() {
  return store.items
    .filter((card) => card.place === "equipped" && card.slot)
    .sort((left, right) => SLOTS.findIndex(([id]) => id === left.slot) - SLOTS.findIndex(([id]) => id === right.slot))
    .map((card) => ({
      ...newPiece(card.slot),
      catalogueId: card.catalogueId,
      name: card.name,
      image: card.image,
      rarity: card.rarity,
      effects: card.effects.filter((effect) => effect.readable && !effect.bad && effect.kind !== PLAGUED_DRAWBACK).map(({ key, label }) => ({ key, label })),
      runes: card.runes.map((name) => ({ id: "", name })),
    }));
}
