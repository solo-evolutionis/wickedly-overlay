import { HAVE, adviceFor, effectLine, kindLine, reasonsFor, slot, verdict } from "./card.js";
import { el, plural } from "./dom.js";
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
const rows = query.getAll("row").map((key) => store.items.find((card) => card.key === key)).filter(Boolean);
const more = Number(query.get("more"));
const look = query.get("look");

function pickup(card) {
  const [first, ...others] = reasonsFor(card);
  const top = [first, ...others].find((reason) => reason?.onEveryRoll);
  return el(
    "article",
    { class: `pickup rarity-${card.rarity}${top ? ` is-${top.name}` : ""}` },
    el(
      "div",
      { class: "pickup-head" },
      slot(card),
      el("div", {}, el("h2", {}, card.name), el("p", { class: "panel-kind" }, kindLine(card))),
    ),
    look && !first && el("p", { class: "pickup-word" }, card.rollWord || "Nothing to roll on this item"),
    first && el("p", { class: `pickup-word is-${first.name}` }, first.word, first.detail && el("small", {}, first.detail)),
    card.effects.length ? el("ul", { class: "effects" }, card.effects.map(effectLine)) : null,
    others.length ? el("ul", { class: "pickup-reasons" }, others.map((reason) => el("li", {}, el("strong", {}, reason.word), reason.detail && el("small", {}, reason.detail)))) : null,
  );
}

function pickupRow(card) {
  const [first] = reasonsFor(card);
  return el(
    "li",
    { class: `offer rarity-${card.rarity}` },
    slot(card, "slot-small"),
    el("div", { class: "offer-text" }, el("h3", { class: "item-name" }, card.name), el("p", {}, kindLine(card))),
    el("p", { class: "verdict" }, first?.word ?? card.rollWord),
  );
}

function pickupPage(cards, rows, more) {
  return [
    ...cards.map(pickup),
    rows.length > 0 && el("section", { class: "pickup-rest" }, el("h2", {}, "Also picked up"), el("ul", {}, rows.map(pickupRow))),
    more > 0 && el("p", { class: "pickup-more" }, `${plural(more, "more new item")} in the app`),
  ].filter(Boolean);
}

async function showPickups() {
  const shown = { cards: cards.filter(Boolean), rows, more };
  const draw = () => document.body.replaceChildren(...pickupPage(shown.cards, shown.rows, shown.more));
  draw();
  await document.fonts.ready;
  // The picture is as high as the screen, so what does not fit is counted instead of cut off.
  while (document.body.scrollHeight > window.innerHeight && (shown.rows.length || shown.cards.length > 1)) {
    (shown.rows.length ? shown.rows : shown.cards).pop();
    shown.more += 1;
    draw();
  }
}

const MOST_ROWS = 4;
const HIGHEST_SHOP = 800; // the list starts below the top of the screen

function offerRow(card) {
  const [word, detail] = verdict(card);
  return el(
    "li",
    { class: `offer rarity-${card.rarity}${adviceFor(card) ? " is-wanted" : ""}` },
    slot(card, "slot-small"),
    el("div", { class: "offer-text" }, el("h3", { class: "item-name" }, card.name), card.activity && el("p", { class: "item-kind" }, card.activity.name), card.effects.map((effect) => el("p", { class: effect.bad ? "is-bad" : "" }, effect.text))),
    el("p", { class: "verdict" }, word, detail && el("small", {}, detail)),
  );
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

function shopList(stops, quiet) {
  return el(
    "article",
    { class: "shop-list" },
    stops.length ? stops.map(shopSection) : el("p", {}, "Nothing to buy or trade now."),
    quiet.length > 0 && el("p", { class: "offer-more offer-quiet" }, `Nothing useful now: ${quiet.join(", ")}`),
  );
}

function offersWorthALook(shop, onScreen) {
  const groups = buildStops().find(({ name }) => name === shop)?.groups;
  const offers = groups ? [...groups.wanted, ...groups.highlighted].filter((card) => onScreen.includes(card.key) && reasonsFor(card).length) : [];
  return { name: shop, offers, trades: offers.filter((card) => card.place === "trade"), rows: offers.length };
}

async function showOneShop(shop, onScreen) {
  const stop = offersWorthALook(shop, onScreen);
  const draw = () => document.body.replaceChildren(el("article", { class: "shop-list is-one-shop" }, stop.offers.length ? shopSection(stop) : el("p", {}, `${shop} has nothing worth a look now.`)));
  draw();
  await document.fonts.ready;
  while (document.body.scrollHeight > HIGHEST_SHOP && stop.rows > 1) {
    stop.rows -= 1;
    draw();
  }
}

async function showShopList() {
  const all = buildStops().map(({ name, cards, groups }) => {
    const offers = [...groups.wanted, ...groups.highlighted, ...groups.payable, ...(store.builds.advice || name === "Items you sold" ? [] : groups.special.filter((card) => card.place === "shop"))];
    const trades = offers.filter((card) => card.place === "trade");
    return { name, offers, trades, rows: Math.min(MOST_ROWS, offers.length), isShop: cards.some((card) => ["shop", "trade", "later"].includes(card.place)) };
  });
  const stops = all.filter(({ offers }) => offers.length);
  const quiet = all.filter(({ offers, isShop }) => isShop && !offers.length).map(({ name }) => name);
  const draw = () => document.body.replaceChildren(shopList(stops, quiet));
  draw();
  await document.fonts.ready;
  // The picture is as high as the screen. The longest shop gives up a row first, so every shop stays visible.
  while (document.body.scrollHeight > window.innerHeight && stops.some(({ rows }) => rows > 0)) {
    const most = Math.max(...stops.map(({ rows }) => rows));
    stops.findLast(({ rows }) => rows === most).rows -= 1;
    draw();
  }
}

if (query.has("shop")) {
  await showOneShop(query.get("shop"), query.getAll("item"));
} else if (query.has("list")) {
  await showShopList();
} else if (query.has("sheet")) {
  document.body.append(el("div", { class: "card-sheet" }, cards.map((card) => el("div", {}, pickup(card)))));
} else {
  await showPickups();
  if (look === "last") document.body.append(el("p", { class: "pickup-more" }, cards[0] ? "No item name found on the screen. This is your last pickup." : "No item name found on the screen."));
}

await document.fonts.ready;
await Promise.all([...document.images].map((image) => image.decode().catch(() => null)));
document.documentElement.dataset.drawn = ""; // card_drawer.py takes the picture now
