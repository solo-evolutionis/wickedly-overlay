import { byRoll, countText, isForBuild, itemRow, itemTile, nextSteps, panelHost, rarityRank, reasonsFor } from "../card.js";
import { el, markCurrent, plural, sideButton } from "../dom.js";
import { isNew, store } from "../store.js";
import { activeText, activitySections, groupByActivity } from "./bounties.js";

const REWARDS = "Bounties and challenges";
const SOLD = "Items you sold";
const enchanted = (card) => card.effects.length > 0;
const reasonRank = (card) => store.status.overlay.highlights.findIndex(({ option }) => option === `highlight-${reasonsFor(card)[0].name}`);

export function buildStops() {
  const stops = new Map();
  const add = (name, card, picture) => {
    if (!stops.has(name)) stops.set(name, { name, picture, cards: [] });
    stops.get(name).cards.push(card);
  };
  for (const card of store.items) {
    if (["shop", "trade", "later"].includes(card.place)) add(card.merchant ?? "Other shop", card, store.pictures[card.merchant] ?? null);
    if (card.activity) add(REWARDS, card, null);
    if (card.place === "sold") add(SOLD, card, null);
  }
  return [...stops.values()].map(describe).sort((left, right) => right.rank - left.rank || left.name.localeCompare(right.name));
}

function describe(stop) {
  const at = (place) => stop.cards.filter((card) => card.place === place);
  const trades = at("trade").sort(byRoll);
  const stock = stop.cards.filter((card) => ["shop", "reward", "sold"].includes(card.place));
  const isHighlighted = (card) => !isForBuild(card) && ["shop", "trade"].includes(card.place) && reasonsFor(card).length > 0;
  const rest = (cards) => cards.filter((card) => !isForBuild(card) && !isHighlighted(card));
  const groups = {
    wanted: [...trades, ...stock].filter(isForBuild),
    highlighted: [...trades, ...stock].filter(isHighlighted).sort((left, right) => reasonRank(left) - reasonRank(right) || byRoll(left, right)),
    payable: rest(trades).filter((card) => card.affordable).sort((left, right) => rarityRank(right) - rarityRank(left) || right.gear - left.gear),
    special: rest(stock).filter(enchanted).sort(byRoll),
    unpayable: rest(trades).filter((card) => !card.affordable),
    plain: rest(stock).filter((card) => !enchanted(card)).sort((left, right) => right.gear - left.gear || left.name.localeCompare(right.name)),
    later: at("later").sort((left, right) => left.stockLevel - right.stockLevel || right.effects.length - left.effects.length || left.name.localeCompare(right.name)),
  };
  const activities = groupByActivity(stop.cards.filter((card) => card.activity));
  const isShop = ![REWARDS, SOLD].includes(stop.name);
  const count = groups.wanted.length || groups.highlighted.length + groups.payable.length + (isShop ? groups.special.length : 0);
  const parts = [
    groups.wanted.length && `${groups.wanted.length} for your build`,
    groups.highlighted.length && `${groups.highlighted.length} worth a look`,
    stock.some((card) => isNew(card) && card.place === "shop") && "new stock",
    groups.payable.length && plural(groups.payable.length, "trade you can pay", "trades you can pay"),
    groups.special.length && plural(groups.special.length, "enchanted item"),
  ].filter(Boolean);
  const fallback = groups.plain.length ? `${countText(groups.plain)}, none enchanted` : groups.unpayable.length ? `${plural(groups.unpayable.length, "trade")}, none you can pay` : "Nothing for sale yet";
  const rank = groups.wanted.length * 1_000_000 + (isShop ? 100_000 : 0) + groups.highlighted.length * 20_000 + groups.payable.filter((card) => card.gear).length * 10_000 + groups.payable.length * 1_000 + groups.special.length * 10 + (groups.plain.length ? 1 : 0);
  return { ...stop, groups, activities, count, rank, detail: parts.join(", ") || fallback };
}

export function sharedPrice(cards) {
  const needed = new Map();
  for (const cost of cards.flatMap((card) => card.price)) {
    const known = needed.get(cost.name) ?? { ...cost, count: 0, trades: 0 };
    needed.set(cost.name, { ...known, count: known.count + cost.count, trades: known.trades + 1 });
  }
  return [...needed.values()]
    .filter((cost) => cost.trades > 1 && cost.held < cost.count)
    .map((cost) => el("p", { class: "group-note" }, `You have ${cost.held} ${cost.name}. These ${cost.trades} trades need ${cost.count} together, so choose.`));
}

function headline(stop) {
  const { wanted, highlighted, payable, special, plain } = stop.groups;
  if (stop.name === REWARDS) return wanted.length ? `${REWARDS} can give you ${plural(wanted.length, "item")} for your build` : "What bounties and challenges can give you";
  if (stop.name === SOLD) return wanted.length ? `You can buy back ${plural(wanted.length, "item")} for your build` : "You can buy these back";
  if (wanted.length) return `${stop.name} has ${plural(wanted.length, "item")} for your build`;
  if (highlighted.length) return `${stop.name} has ${plural(highlighted.length, "item")} worth a look`;
  if (payable.length) return `${stop.name} has ${plural(payable.length, "trade")} you can pay for`;
  if (special.length) return `${stop.name} sells ${plural(special.length, "enchanted item")}`;
  return plain.length ? `${stop.name} has nothing special now` : `${stop.name} has nothing for you yet`;
}

function group(title, cards, build, note = null) {
  return cards.length ? el("section", { class: "group" }, el("h2", {}, title), note, build(cards)) : null;
}

export function renderNextStop(main, wantedName) {
  const stops = buildStops();
  const panel = panelHost();
  const work = el("section", { class: "work" });
  const rows = (cards) => el("div", { class: "rows" }, cards.map((card) => itemRow(card, panel.showCard)));
  const tiles = (cards) => el("div", { class: "tiles" }, cards.map((card) => itemTile(card, panel.showCard)));
  const buttons = new Map();

  const shopSections = (stop) => {
    const { wanted, highlighted, payable, special, unpayable, plain, later } = stop.groups;
    return [
      group("For your build", wanted, rows, sharedPrice(wanted)),
      group("Worth a look", highlighted, rows, sharedPrice(highlighted)),
      group("Trades you can pay", payable, rows, sharedPrice(payable)),
      group("Enchanted", special, rows),
      group("Trades you cannot pay yet", unpayable, rows),
      group(special.length ? "Everything else" : "In stock", plain, tiles),
      later.length ? el("details", { class: "later" }, el("summary", {}, `${countText(later)} at higher shop levels`), tiles(later)) : null,
    ].filter(Boolean);
  };

  const shopLead = (stop) => {
    const level = stop.cards.find((card) => card.shopLevel !== null)?.shopLevel;
    const facts = [level !== undefined && `Shop level ${level}`, stop.cards.some((card) => card.place === "shop") && `${countText(stop.cards.filter((card) => card.place === "shop"))} now`].filter(Boolean);
    const place = stop.cards.find((card) => card.merchantPlace)?.merchantPlace;
    return [facts.length && `${facts.join(", ")}.`, place].filter(Boolean).join(" ");
  };

  const show = (stop, isChoice = false) => {
    const { wanted, highlighted, payable, special, unpayable, plain } = stop.groups;
    const hasActivities = stop.activities.length > 0;
    const { advice } = store.builds;
    const isNothingForBuild = !isChoice && stop.name !== wantedName && advice?.done < advice?.total && !stops.some(({ groups }) => groups.wanted.length);
    const about = hasActivities ? activeText(stop.activities) : shopLead(stop);
    const lead = isNothingForBuild ? `${headline(stop)}. ${about}` : about;
    work.replaceChildren(
      el("h1", {}, isNothingForBuild ? "No shop or reward has anything for your build now" : headline(stop)),
      lead && el("p", { class: "lead" }, lead),
      ...(advice && !isChoice ? nextSteps(advice, panel.showCard) : []),
      ...(hasActivities ? activitySections(stop.activities, rows) : shopSections(stop)),
    );
    work.scrollTop = 0;
    markCurrent(side, buttons.get(stop.name));
    const first = stop.activities[0]?.useful[0] ?? wanted[0] ?? highlighted[0] ?? payable[0] ?? special[0] ?? unpayable[0] ?? plain[0];
    if (first) panel.showCard(first);
    else panel.clear();
    if (isChoice) history.replaceState(null, "", `#next/${encodeURIComponent(stop.name)}`);
  };

  const side = el("nav", { class: "side", "aria-label": "Merchants" }, el("h2", {}, "Where to go"));
  for (const stop of stops) {
    const button = sideButton({ title: stop.name, detail: stop.detail, count: stop.count, picture: stop.picture, dim: !stop.count, onclick: () => show(stop, true) });
    buttons.set(stop.name, button);
    side.append(button);
  }
  side.append(el("p", { class: "side-note" }, "A shop shows here after you have talked to its merchant."));
  if (!store.builds.builds.length) side.prepend(el("p", { class: "side-note" }, "Make a build to see what to buy. ", el("a", { href: "#builds/new" }, "New build")));
  main.replaceChildren(side, work, panel.host);
  show(stops.find((stop) => stop.name === wantedName) ?? stops[0]);
}
