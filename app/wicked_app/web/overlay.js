import { HAVE, adviceFor, answerFor, cardOf, effectLine, isForBuild, kindLine, partSlot, placeLine, reasonsFor, slot, stepPiece, verdict, wantedClass } from "./card.js";
import { el, plural } from "./dom.js";
import { sign } from "./marks.js";
import { buildStops, sharedPrice } from "./pages/next-stop.js";
import { loadStore, store } from "./store.js";

await loadStore();
const query = new URLSearchParams(location.search);
const wanted = query.getAll("card");
const example = () => {
  const mine = store.items.filter((card) => HAVE.has(card.place));
  return mine.find((card) => reasonsFor(card).length) ?? mine.find((card) => card.slot && card.effects.length) ?? mine[0];
};
const cards = wanted.length ? wanted.map((key) => store.items.find((card) => card.key === key)) : [example()];
const look = query.get("look");
const highest = Number(query.get("height")) || window.innerHeight; // places.py knows how high each place is

// What does not fit is counted instead of cut off. shorten() leaves out the least useful part, or says false.
async function fit(draw, shorten, host = document.body) {
  draw();
  await document.fonts.ready;
  while (host.scrollHeight > highest && shorten()) draw();
}

const KEYS = [["F7", "Shops", "shopList"], ["F8", "Build", "buildList"], ["F9", "Item", "itemCard"]];

function keysLine(openKey) {
  const keys = KEYS.filter(([, , part]) => store.status.overlay[part].on);
  return keys.length > 0 && el("p", { class: "list-keys" }, keys.map(([key, name]) => el("span", { class: key === openKey ? "is-open" : "" }, el("kbd", {}, key), name)));
}

function pickup(card, shown) {
  const [first, ...others] = reasonsFor(card);
  const [word, detail] = verdict(card);
  const { note } = answerFor(card);
  const top = [first, ...others].find((reason) => reason?.onEveryRoll);
  return el(
    "article",
    { class: `pickup rarity-${card.rarity}${wantedClass(card)}${top ? ` is-${top.name}` : ""}` },
    el(
      "div",
      { class: "pickup-head" },
      slot(card),
      el("div", {}, el("h2", {}, card.name), el("p", { class: "panel-kind" }, kindLine(card))),
    ),
    !first && el("p", { class: "pickup-word" }, sign(answerFor(card).kind), word || "Nothing to roll on this item", detail && el("small", {}, detail)),
    first && el("p", { class: `pickup-word is-${first.name}` }, sign(answerFor(card).kind), word, first.detail && el("small", {}, first.detail)),
    note && el("p", { class: "panel-note" }, note),
    shown.effects > 0 && el("ul", { class: "effects" }, card.effects.slice(0, shown.effects).map(effectLine)),
    shown.reasons > 0 && el("ul", { class: "pickup-reasons" }, others.slice(0, shown.reasons).map((reason) => el("li", {}, el("strong", {}, reason.word), reason.detail && el("small", {}, reason.detail)))),
    shown.hidden > 0 && el("p", { class: "offer-more offer-quiet" }, `${shown.hidden} more in the app`),
  );
}

async function showCard(card, host, message) {
  const shown = { reasons: Math.max(0, reasonsFor(card).length - 1), effects: card.effects.length, hidden: 0 };
  const draw = () => host.replaceChildren(...[pickup(card, shown), message].filter(Boolean));
  const shorten = () => {
    const part = shown.reasons > 0 ? "reasons" : "effects";
    if (shown[part] === 0) return false;
    shown[part] -= 1;
    shown.hidden += 1;
    return true;
  };
  await fit(draw, shorten, host);
}

function pickupLine(card) {
  return el(
    "li",
    { class: `offer rarity-${card.rarity}${wantedClass(card)}` },
    slot(card, "slot-line"),
    el("h3", { class: "item-name" }, card.name),
    el("p", { class: "verdict" }, sign(answerFor(card).kind), verdict(card)[0]),
  );
}

async function showPickups() {
  const keys = query.getAll("pickup");
  const shown = keys.length ? keys.map((key) => store.items.find((card) => card.key === key)).filter(Boolean) : [example()].filter(Boolean);
  let more = Number(query.get("more"));
  const draw = () => document.body.replaceChildren(
    el(
      "article",
      { class: "pickup-lines" },
      el("ul", {}, shown.map(pickupLine)),
      more > 0 && el("p", { class: "offer-more" }, `${plural(more, "more new item")} in the app`),
    ),
  );
  const shorten = () => {
    if (shown.length < 2) return false;
    shown.pop();
    more += 1;
    return true;
  };
  await fit(draw, shorten);
}

const MOST_ROWS = 4;

function row(card, name, lines, word, detail) {
  return el(
    "li",
    { class: `offer rarity-${card.rarity}${wantedClass(card)}` },
    slot(card, "slot-small"),
    el("div", { class: "offer-text" }, el("h3", { class: "item-name" }, name), lines),
    el("p", { class: "verdict" }, sign(answerFor(card).kind), word, detail && el("small", {}, detail)),
  );
}

function offerRow(card) {
  const lines = [card.activity && el("p", { class: "item-kind" }, card.activity.name), card.effects.map((effect) => el("p", { class: effect.bad ? "is-bad" : "" }, effect.text)), answerFor(card).note && el("p", {}, answerFor(card).note)];
  return row(card, card.name, lines, ...verdict(card));
}

function shopSection({ name, offers, trades, rows }) {
  const hidden = offers.length - rows;
  return el(
    "section",
    {},
    el("div", { class: "shop-head" }, el("h2", {}, name), hidden > 0 && el("p", { class: "offer-more" }, `${hidden}${rows > 0 ? " more" : ""} in the app`)),
    rows > 0 && sharedPrice(trades),
    rows > 0 && el("ul", {}, offers.slice(0, rows).map(offerRow)),
  );
}

function shopList(stops, quietText, left) {
  return el(
    "article",
    { class: "shop-list" },
    stops.length ? stops.map(shopSection) : el("p", {}, "Nothing to buy or trade now."),
    left > 0 && el("p", { class: "offer-more offer-quiet" }, `${plural(left, "more place")} in the app`),
    quietText && el("p", { class: "offer-more offer-quiet" }, quietText),
    keysLine("F7"),
  );
}

function offersWorthALook(shop, onScreen) {
  const groups = buildStops().find(({ name }) => name === shop)?.groups;
  const offers = groups ? [...groups.wanted, ...groups.highlighted].filter((card) => onScreen.includes(card.key) && reasonsFor(card).length) : [];
  return { name: shop, offers, trades: offers.filter((card) => card.place === "trade"), rows: offers.length };
}

async function showOneShop(shop, onScreen) {
  const stop = offersWorthALook(shop, onScreen);
  const draw = () => document.body.replaceChildren(el("article", { class: "shop-list is-one-shop" }, stop.offers.length ? shopSection(stop) : el("p", {}, `${shop} has nothing worth a look now.`), keysLine()));
  const shorten = () => {
    if (stop.rows < 2) return false;
    stop.rows -= 1;
    return true;
  };
  await fit(draw, shorten);
}

const usefulness = (card) => (isForBuild(card) ? 2 : reasonsFor(card).length ? 1 : 0);

async function showShopList() {
  const all = buildStops().map(({ name, cards, groups }) => {
    const offers = [...groups.wanted, ...groups.highlighted, ...groups.payable, ...(store.builds.advice || name === "Items you sold" ? [] : groups.special.filter((card) => card.place === "shop"))];
    const trades = offers.filter((card) => card.place === "trade");
    return { name, offers, trades, rows: Math.min(MOST_ROWS, offers.length), isShop: cards.some((card) => ["shop", "trade", "later"].includes(card.place)) };
  });
  const stops = all.filter(({ offers }) => offers.length);
  const quiet = all.filter(({ offers, isShop }) => isShop && !offers.length).map(({ name }) => name);
  const quietCount = quiet.length ? `Nothing useful now: ${plural(quiet.length, "merchant")}` : "";
  let quietText = quiet.length ? `Nothing useful now: ${quiet.join(", ")}` : "";
  let left = 0;
  const best = Math.max(0, ...stops.flatMap(({ offers }) => offers.map(usefulness)));
  const draw = () => document.body.replaceChildren(shopList(stops, quietText, left));
  const shorten = () => {
    const lastUse = ({ offers, rows }) => usefulness(offers[rows - 1]);
    const lesser = stops.filter((stop) => stop.rows > 0 && lastUse(stop) < best);
    if (quietText !== quietCount) quietText = quietCount;
    else if (lesser.length) {
      const least = Math.min(...lesser.map(lastUse));
      shortenLongest(lesser.filter((stop) => lastUse(stop) === least));
    } else if (stops.at(-1)?.rows === 0) {
      stops.pop();
      left += 1;
    } else if (stops.length) shortenLongest(stops);
    else return false;
    return true;
  };
  await fit(draw, shorten);
}

function shortenLongest(parts) {
  const most = Math.max(...parts.map(({ rows }) => rows));
  parts.findLast(({ rows }) => rows === most).rows -= 1;
}

const nameOf = (need) => need.label ?? need.name;
const sentences = (...parts) => parts.filter(Boolean).map((part) => `${part.replace(/\.$/, "")}.`).join(" ");

function stepLines({ steps, wearNow }) {
  const line = (mark, title, detail, where) => ({ content: el("li", {}, sign(mark), el("strong", {}, title), detail && el("span", { class: "offer-more" }, ` ${detail}`), `. ${where}`) });
  return [
    ...steps.map((step) => line(step.mark, `${step.action}: ${step.name}`, stepPiece(step), step.where)),
    ...wearNow.map(({ cardId, note }) => {
      const card = cardOf(cardId);
      return line("wear", `Until then: ${card.name}`, "", sentences(!HAVE.has(card.place) && placeLine(card), note));
    }),
  ];
}

function sourceText(need) {
  const card = cardOf(need.cardId);
  if (need.transfer) return sentences(card.name, !HAVE.has(card.place) && placeLine(card), answerFor(card).note);
  const word = need.status === "have" ? "You have it" : card && adviceFor(card)?.word;
  return sentences(word, card && placeLine(card), need.note);
}

// One line per kind and source, so it is clear what is a gem and what is an enchantment.
function partLines(title, needs, warning = "") {
  const textOf = (need) => (need.status === "missing" ? need.note : sourceText(need));
  const open = needs.filter(({ status }) => !["done", "comes"].includes(status));
  return [...Map.groupBy(open, textOf)].map(([text, alike], index) => ({
    count: alike.length,
    content: el(
      "li",
      {},
      index === 0 && el("span", { class: "part-title" }, `${title}: `),
      alike.map((need) => el("span", { class: "part-name" }, need.label ? null : partSlot(need, "slot-part"), nameOf(need))),
      el("p", { class: "offer-more" }, text),
      index === 0 && warning && el("p", { class: "is-warning" }, warning),
    ),
  }));
}

function missingLines(piece) {
  const isInSteps = store.builds.advice.steps.some((step) => step.piece === piece.name && step.name === piece.name);
  const baseText = piece.base.status === "missing" ? piece.base.note : sourceText(piece.base);
  const effects = piece.effects.filter(({ status }) => status === "missing");
  return [
    !["done", "comes"].includes(piece.base.status) && !isInSteps && baseText && { count: 1, content: el("li", {}, baseText) },
    ...partLines(piece.gemSlots === null ? "Gems" : `Gems, ${plural(piece.gemSlots, "slot")}`, piece.gems, piece.makeRoom),
    ...partLines("Enchantments", piece.effects.filter(({ status }) => status !== "missing")),
    effects.length > 0 && { count: effects.length, content: el("li", {}, el("span", { class: "part-title" }, "Enchantments: "), effects.map(nameOf).join(", ")) },
    ...partLines("Runes", piece.runes),
  ].filter(Boolean);
}

const shownLines = ({ lines, rows }) => el("ul", {}, lines.slice(0, rows).map(({ content }) => content));

function buildItem(item) {
  const card = cardOf(item.base.cardId);
  const [word] = card ? verdict(card) : ["Not yours yet"];
  return el(
    "div",
    { class: `build-item rarity-${card?.rarity ?? item.rarity}` },
    el(
      "div",
      { class: "offer" },
      card ? slot(card, "slot-line") : partSlot(item, "slot-line"),
      el("h3", { class: "item-name" }, card?.name ?? item.name),
      el("p", { class: "offer-more" }, `${word}, ${item.done} of ${item.total}`),
    ),
    shownLines(item),
  );
}

const countOf = (parts) => parts.flatMap(({ lines, rows }) => lines.slice(0, rows)).reduce((sum, { count }) => sum + count, 0);

function buildList(build, steps, items, hidden, readyText) {
  const { advice, classes } = store.builds;
  const unlocked = new Set(classes.flatMap(({ traits }) => traits).filter((trait) => trait.unlocked).map(({ id }) => id));
  const traitsText = `${build.traits.filter(({ id }) => unlocked.has(id)).length} of ${plural(build.traits.length, "trait")} unlocked`;
  const [trait] = advice.traitWeapons;
  const rest = [hidden > 0 && `${hidden} more in the app`, build.traits.length > 0 && traitsText].filter(Boolean);
  return el(
    "article",
    { class: "shop-list build-list" },
    el("div", { class: "shop-head" }, el("h1", {}, build.name), el("p", { class: "offer-more" }, `${advice.done} of ${advice.total} ready`)),
    steps.rows > 0 && el("section", {}, el("h2", {}, "Next steps"), shownLines(steps)),
    items.length > 0 && el("section", {}, items.map(buildItem)),
    readyText && el("p", { class: "offer-more offer-quiet" }, readyText),
    rest.length > 0 && el("p", { class: "offer-more offer-quiet" }, rest.join(". ")),
    trait?.weapon && el("p", { class: "offer-more" }, `${trait.traits[0]}, ${trait.points} of ${trait.cost} points: use ${trait.weapon.name}`),
    keysLine("F8"),
  );
}

async function showBuildList() {
  const build = store.builds.builds.find(({ active }) => active);
  if (!build) {
    document.body.replaceChildren(el("article", { class: "shop-list build-list" }, el("h1", {}, "No build in use"), el("p", {}, "Choose one in the app, on the Builds page."), keysLine("F8")));
    return;
  }
  const { pieces } = store.builds.advice;
  const part = (lines, piece = {}) => ({ ...piece, lines, rows: lines.length });
  const steps = part(stepLines(store.builds.advice));
  const isThere = ({ base }) => base.status === "done";
  const items = pieces.filter(({ done, total }) => done < total).sort((left, right) => isThere(right) - isThere(left)).map((piece) => part(missingLines(piece), piece)).filter(({ rows }) => rows > 0);
  const ready = pieces.filter(({ done, total }) => done === total).map(({ name }) => name);
  let readyText = ready.length ? `Ready: ${ready.join(", ")}` : "";
  const everything = countOf(items);
  const draw = () => document.body.replaceChildren(buildList(build, steps, items, everything - countOf(items), readyText));
  const shorter = ready.length ? `${plural(ready.length, "item")} ready` : "";
  const shorten = () => {
    if (readyText !== shorter) readyText = shorter;
    else if (items.some(({ rows }) => rows > 1)) shortenLongest(items);
    else if (items.length) items.pop();
    else if (steps.rows > 1) steps.rows -= 1;
    else return false;
    return true;
  };
  await fit(draw, shorten);
}

if (query.has("shop")) {
  await showOneShop(query.get("shop"), query.getAll("item"));
} else if (query.has("list")) {
  await showShopList();
} else if (query.has("build")) {
  await showBuildList();
} else if (query.has("sheet")) {
  const cells = cards.map(() => el("div"));
  document.body.append(el("div", { class: "card-sheet", style: `--highest: ${highest}px` }, cells));
  await Promise.all(cards.map((card, index) => showCard(card, cells[index])));
} else if (query.has("look")) {
  const [card] = cards;
  const message = look === "last" && el("p", { class: "pickup-more" }, card ? "No item name found on the screen. This is your last pickup." : "No item name found on the screen.");
  if (card) await showCard(card, document.body, message);
  else document.body.replaceChildren(message);
} else {
  await showPickups();
}

await document.fonts.ready;
await Promise.all([...document.images].map((image) => image.decode().catch(() => null)));
document.documentElement.dataset.drawn = ""; // card_drawer.py takes the picture now
