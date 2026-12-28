import { slot } from "../card.js";
import { el, emptyState, picker, searchBox } from "../dom.js";
import { loadLookup, store } from "../store.js";

const SLOTS = [
  ["weapon", "Weapon", 2], ["shield", "Shield", 256], ["offhand", "Off-hand", 7168], ["bow", "Bow", 4], ["helmet", "Helmet", 16],
  ["body", "Body armour", 8], ["gloves", "Gloves", 64], ["trousers", "Trousers", 32], ["ring", "Ring", 128],
];
const RARITIES = [["magical", "Magical"], ["plagued", "Plagued"], ["legendary", "Legendary"], ["common", "Common"]];
const SHOWN = 24;
const slotInfo = (id) => SLOTS.find(([slotId]) => slotId === id);
const newPiece = (id) => ({ slot: id, catalogueId: null, name: "", image: null, rarity: "magical", effects: [], gems: [], runes: [] });

export async function showEditor(work, panel, build, { onsave, oncancel }) {
  const draft = structuredClone({ name: "", pieces: [], ...build });
  work.replaceChildren(el("p", { class: "loading" }, "Loading the item list"));
  const lookup = await loadLookup();
  if (!work.isConnected) return;

  const name = el("input", { type: "text", maxLength: 80, value: draft.name, required: true, oninput: () => { draft.name = name.value; } });
  const list = el("div", {});
  const error = el("p", { class: "form-error", role: "alert" });
  const save = el("button", { class: "button", type: "submit" }, "Save build");

  const draw = (focus = null) => {
    list.replaceChildren(...draft.pieces.map((piece, index) => pieceEditor(piece, index)));
    if (!draft.pieces.length) list.replaceChildren(emptyState("No items yet", "Add the items of your build below. You can also start from what you wear now.", fromEquipped));
    if (focus) list.querySelector(focus)?.focus();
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

  const pieceEditor = (piece, index) => {
    const [, title, flag] = slotInfo(piece.slot);
    const id = `piece-${index}`;
    const items = lookup.items.filter((item) => item.slot === piece.slot).map((item) => ({ ...item, detail: item.type }));
    const enchantments = lookup.enchantments
      .filter((entry) => entry.fits & flag && (entry.rarity === piece.rarity || (piece.rarity === "plagued" && entry.rarity === "magical")))
      .filter((entry) => !piece.effects.some((effect) => effect.key === entry.key))
      .map((entry) => ({ ...entry, name: entry.label }));
    const parts = (key, label, entries, toPart, hint) =>
      el(
        "div",
        { class: "parts" },
        el("h3", {}, label),
        el(
          "ul",
          {},
          piece[key].map((part, position) =>
            el(
              "li",
              {},
              part.label ?? part.name,
              el("button", { type: "button", class: "remove", "aria-label": `Remove ${part.label ?? part.name}`, onclick: () => { piece[key].splice(position, 1); draw(`#${id}-${key}`); } }, "Remove"),
            ),
          ),
        ),
        el(
          "button",
          { type: "button", class: "link", id: `${id}-${key}`, onclick: () => choose(`${label} for your ${title.toLowerCase()}`, entries, (entry) => { piece[key].push(toPart(entry)); draw(`#${id}-${key}`); }, hint) },
          `Add ${label.toLowerCase().replace(/s$/, "")}`,
        ),
      );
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
        el("button", { type: "button", class: "link", id: `${id}-item`, onclick: () => choose(`Choose a ${title.toLowerCase()}`, items, (item) => { Object.assign(piece, { catalogueId: item.id, name: item.name, image: item.image }); draw(`#${id}-item`); }) }, piece.name ? "Change item" : "Choose item"),
        el("button", { type: "button", class: "remove", "aria-label": `Remove ${piece.name || title}`, onclick: () => { draft.pieces.splice(index, 1); draw(); add.querySelector("select").focus(); } }, "Remove"),
      ),
      rarity,
      piece.rarity === "common" ? null : parts("effects", "Enchantments", enchantments, ({ key, label }) => ({ key, label }), piece.slot === "ring" ? "Rings cannot be changed later. The app looks for a ring that already has these." : "Only enchantments that fit this item type are shown."),
      parts("gems", "Gems", lookup.items.filter((item) => item.category === "gems"), ({ id: gemId, name: gemName }) => ({ id: gemId, name: gemName })),
      flag & (2 | 4 | 256 | 7168) ? parts("runes", "Runes", runes, ({ id: runeId, name: runeName }) => ({ id: runeId, name: runeName })) : null,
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
    el("h1", {}, build?.id ? "Change build" : "New build"),
    el("label", { class: "field" }, el("span", {}, "Build name"), name),
    list,
    add,
    error,
    el("div", { class: "actions" }, save, el("button", { type: "button", class: "link", onclick: oncancel }, "Cancel")),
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
  work.replaceChildren(form);
  draw();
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
      effects: card.effects.filter((effect) => effect.readable && !effect.bad).map(({ key, label }) => ({ key, label })),
      runes: card.runes.map((name) => ({ id: "", name })),
    }));
}
