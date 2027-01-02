import { el, isNarrow, plural } from "./dom.js";
import { slotMark } from "./marks.js";
import { isNew, store } from "./store.js";

export const HAVE = new Set(["equipped", "bag", "stash", "quest"]);
export const NOW = new Set(["shop", "trade", "sold"]);

const RARITY_RANK = { legendary: 3, plagued: 2, magical: 1 };
export const rarityRank = (card) => RARITY_RANK[card.rarity] ?? 0;
export const byRoll = (left, right) => (right.roll ?? -1) - (left.roll ?? -1) || left.name.localeCompare(right.name);

const RARITY = { common: "Common", magical: "Magical", plagued: "Plagued", legendary: "Legendary" };
const STAT_ICONS = [
  [/lifesteal/, "lifesteal"], [/drain health|health.*(per second|regen)/, "healthregen"], [/max health/, "maxhealth"],
  [/heal/, "healing"], [/max stamina/, "maxstamina"], [/stamina (recovery|regen)/, "staminaregen"],
  [/stamina cost/, "staminacost"], [/stamina/, "stamina"], [/max focus/, "maxfocus"], [/focus cost/, "focuscost"],
  [/focus gain|focus on|focus per/, "focusgain"], [/focus/, "focus"], [/armou?r/, "armor"], [/weight|equip load/, "weight"],
  [/experience/, "experience"], [/poise/, "poisedefense"], [/stagger damage/, "staggerdamage"],
  [/stagger/, "staggerresistance"], [/critical/, "critical"], [/attack speed/, "attackspeed"],
  [/fire resist/, "fireresistance"], [/fire|burn/, "firedamage"], [/(cold|ice|frost) resist/, "iceresistance"],
  [/cold|ice |frost/, "icedamage"], [/lightning resist/, "lightningresistance"], [/lightning|electr/, "lightningdamage"],
  [/plague resist/, "plagueresistance"], [/plague|infect/, "plaguedamage"], [/movement/, "movementspeed"],
  [/bleed/, "bleed"], [/spell/, "spelldamage"], [/durability/, "durability"], [/parry/, "parrywindow"],
  [/barrier/, "barrier"], [/power/, "power"], [/damage/, "damage"],
];

export const cardOf = (id) => store.items.find((card) => card.id === id);

const NO_ANSWER = { kind: null, word: "", detail: "", note: "", reasons: [] };
export const answerFor = (card) => store.builds.answers[card.key] ?? NO_ANSWER;

export const reasonsFor = (card) => answerFor(card).reasons;

// The answer of Python, when it comes from the build. The switches in Settings do not change it.
export const adviceFor = (card) => (["wear", "part", "donor", "gem"].includes(answerFor(card).kind) ? answerFor(card) : null);

// What you wear needs no mark, and what you have is no offer to look at.
function markFor(card) {
  const { kind } = answerFor(card);
  return card.place === "equipped" || (kind === "look" && HAVE.has(card.place)) ? null : kind;
}

export function wantedClass(card) {
  const advice = adviceFor(card);
  return advice ? ` is-wanted${["donor", "gem"].includes(advice.kind) ? " is-taken-out" : ""}` : "";
}

// The lists show an item for the build only when that reason is on in Settings.
export const isForBuild = (card) => reasonsFor(card).some(({ name }) => ["build", "donor"].includes(name));

export function kindLine(card) {
  const rarity = card.rarity === "common" ? "" : RARITY[card.rarity] ?? "";
  const type = rarity ? card.type.toLowerCase() : card.type;
  return [[rarity, type].filter(Boolean).join(" "), card.gear && card.level ? `item level ${card.level}` : ""].filter(Boolean).join(", ");
}

const placeOf = (activity) => (activity.area ? ` in ${activity.area}` : "");

export function activityLine(activity) {
  const kind = activity.kind === "bounty" ? "Bounty" : "Challenge";
  return `${kind}${placeOf(activity)}${activity.goal ? `: ${activity.goal}` : ""}`;
}

export function placeLine(card) {
  if (card.activity) return `Reward for the ${card.activity.kind} ${card.activity.name}${placeOf(card.activity)}`;
  if (card.place === "shop") return `${card.merchant ?? "A merchant"} sells this now`;
  if (card.place === "later") return `${card.merchant} sells this later. The shop is level ${card.shopLevel}, this is ${card.stockLevel ? `level ${card.stockLevel} stock` : "early stock"}`;
  if (card.place === "trade") return `Trade with ${card.merchant}`;
  const places = { equipped: "Equipped", bag: "In your bag", stash: "In a chest in your realm", quest: "With your realm items", sold: "You sold this. You can buy it back", reward: "Reward for a bounty or challenge" };
  return places[card.place] ?? "";
}

export const priceText = (card) => card.price.map((cost) => `${cost.count} ${cost.name}`).join(", ");

export function missingText(card) {
  const missing = card.price.filter((cost) => cost.held < cost.count);
  return missing.length ? `You have ${missing.map((cost) => `${cost.held} of ${cost.count} ${cost.name}`).join(", ")}` : "You can pay for this";
}

export function slot(card, size = "") {
  const mark = markFor(card);
  return el(
    "span",
    { class: `slot rarity-${card.rarity ?? "common"} ${size}` },
    card.image ? el("img", { src: `/${card.image}`, alt: "", loading: "lazy" }) : el("span", { class: "slot-letter" }, card.name[0]),
    card.quantity > 1 ? el("span", { class: "quantity" }, String(card.quantity)) : null,
    mark && slotMark(mark),
  );
}

// A part of a build that is no item of the player. It has the picture of the game.
export function partSlot({ name, image, rarity }, size = "") {
  return el("span", { class: `slot rarity-${rarity ?? "common"} ${size}` }, image ? el("img", { src: `/${image}`, alt: "", loading: "lazy" }) : el("span", { class: "slot-letter" }, name[0]));
}

export function verdict(card) {
  const { word, detail } = answerFor(card);
  return [word, card.place === "trade" ? priceText(card) : detail];
}

const newTag = (card) => isNew(card) && el("span", { class: "new-tag" }, "New");

const QUIET_WORDS = new Set(["Wait", "Not yet", "Skip", "Low roll", "Fair roll", "Roll not known"]);
export const loudness = (word) => (QUIET_WORDS.has(word) ? "is-quiet" : "");

export function itemRow(card, onselect, title = null) {
  const [word, detail] = verdict(card);
  return el(
    "button",
    { type: "button", class: `item-row rarity-${card.rarity}${wantedClass(card)}`, "data-card": card.key, onclick: (event) => onselect(card, event.currentTarget) },
    slot(card),
    el(
      "span",
      { class: "item-text" },
      el("span", { class: "item-name" }, title ?? card.name, newTag(card)),
      el("span", { class: "item-kind" }, title ? `${card.name}. ${placeLine(card)}` : kindLine(card)),
      card.effects.map((effect) => el("span", { class: effect.bad ? "item-effect is-bad" : "item-effect" }, effect.text)),
      card.place === "trade" && !card.affordable ? el("span", { class: "item-kind" }, missingText(card)) : null,
    ),
    word || detail ? el("span", { class: `verdict ${loudness(word)}` }, word, detail && el("small", {}, detail)) : null,
  );
}

export function itemTile(card, onselect) {
  return el(
    "button",
    { type: "button", class: `item-tile rarity-${card.rarity}${wantedClass(card)}`, "data-card": card.key, onclick: (event) => onselect(card, event.currentTarget) },
    slot(card, "slot-tile"),
    el("span", { class: "item-name" }, card.name, newTag(card)),
    adviceFor(card) && el("strong", { class: loudness(adviceFor(card).word) }, adviceFor(card).word),
  );
}

function levelFact({ requiredLevel, heroLevel }) {
  const needed = requiredLevel ? `Required level ${requiredLevel}` : "";
  const tooLow = heroLevel ? `Your level is ${heroLevel}, too low for this item` : "";
  return [needed, tooLow].filter(Boolean).join(". ");
}

function gearFacts(card) {
  return [
    levelFact(card),
    card.gems?.length && `Gems: ${card.gems.join(", ")}`,
    card.gemSlots > (card.gems?.length ?? 0) && plural(card.gemSlots - (card.gems?.length ?? 0), "free gem slot"),
    card.runes?.length && `Runes: ${card.runes.join(", ")}`,
    card.potential > 0 && plural(card.potential, "potential point"),
    card.rerolls > 0 && `Re-rolled ${plural(card.rerolls, "time")}`,
    card.exalted && "Exalted. No ember can change it, except a Void Ember",
  ].filter(Boolean);
}

function rollBar({ word, barRoll, barLimit }) {
  if (!word) return null;
  return el(
    "span",
    { class: `roll is-${word.toLowerCase().replace(" ", "-")}` },
    el("span", { class: "roll-bar", style: `--roll: ${barRoll}%; --limit: ${barLimit}%`, "aria-hidden": "true" }),
    word,
  );
}

function rollLimits({ word, levelBest, gameBest, range }) {
  if (!word || !levelBest) return range && `Can be ${range.replace("-", " to ")}`;
  if (word === "Perfect") return "The best in the game";
  return levelBest === gameBest ? `Best in the game: ${gameBest}` : `Best at this item level: ${levelBest}. In the game: ${gameBest}`;
}

export function effectIcon({ key }) {
  const name = STAT_ICONS.find(([pattern]) => pattern.test(key))?.[1];
  return el("span", { class: "effect-icon" }, name && store.status.gameArt ? el("img", { src: `/assets/ui/stat-${name}.png`, alt: "" }) : null);
}

export function effectLine(effect) {
  const detail = [rollLimits(effect), effect.note].filter(Boolean).join(". ");
  return el(
    "li",
    { class: effect.bad ? "effect is-bad" : "effect" },
    effectIcon(effect),
    el(
      "span",
      {},
      effect.text,
      rollBar(effect),
      detail && el("small", {}, detail),
    ),
  );
}

export const stepPiece = ({ name, piece }) => (piece && piece !== name ? `For ${piece}` : "");

// Python chooses the steps. Every page shows them in this way.
export function nextSteps({ steps, wearNow }, onselect) {
  const step = (title, detail, where, cardId) => {
    const card = cardOf(cardId);
    return el("li", { class: "need" }, el("div", { class: "need-line" }, el("div", {}, title), detail && el("strong", {}, detail)), el("p", { class: "group-note" }, where), card && itemRow(card, onselect));
  };
  const list = (title, rows) => rows.length > 0 && el("section", { class: "group" }, el("h2", {}, title), el("ul", { class: "needs" }, rows));
  return [
    list("Next steps", steps.map((entry) => step(`${entry.action}: ${entry.name}`, stepPiece(entry), entry.where, entry.cardId))),
    list("Wear until then", wearNow.map(({ cardId, note }) => step(cardOf(cardId).name, "", `${note}.`, cardId))),
  ].filter(Boolean);
}

export function itemPanel(card, extra = null) {
  const advice = adviceFor(card);
  const { note } = answerFor(card);
  const facts = gearFacts(card);
  const owned = card.owned && ["shop", "trade", "later", "reward", "sold"].includes(card.place) ? `You already own ${card.owned}` : "";
  return el(
    "article",
    { class: `item-panel rarity-${card.rarity ?? "common"}` },
    card.image ? el("img", { class: "hero", src: `/${card.image}`, alt: "" }) : null,
    el("h2", {}, card.name),
    el("p", { class: "panel-kind" }, kindLine(card)),
    placeLine(card) &&
      el(
        "div",
        { class: `call${wantedClass(card)}` },
        advice && el("strong", { class: loudness(advice.word) || "advice" }, `${advice.word}. ${advice.detail}`),
        note && el("span", {}, note),
        el("strong", {}, placeLine(card)),
        card.place === "trade" && el("span", {}, `Costs ${priceText(card)}. ${missingText(card)}.`),
        owned && el("span", {}, `${owned}.`),
      ),
    card.effects?.length ? el("ul", { class: "effects" }, card.effects.map(effectLine)) : null,
    facts.length ? el("ul", { class: "facts" }, facts.map((fact) => el("li", {}, fact))) : null,
    card.gear && !card.effects.length ? el("p", { class: "panel-note" }, "No enchantments.") : null,
    extra,
  );
}

export function panelHost() {
  const host = el("aside", { class: "panel", "aria-label": "Selected item" });
  let opener = null;
  const release = () => document.querySelectorAll("[data-card][aria-pressed]").forEach((button) => button.removeAttribute("aria-pressed"));
  const close = () => {
    host.classList.remove("is-open");
    if (isNarrow()) release();
    opener?.focus();
  };
  host.addEventListener("keydown", (event) => event.key === "Escape" && close());
  const show = (content, source = null) => {
    host.replaceChildren(el("button", { type: "button", class: "button panel-close", onclick: close }, "Close"), content);
    host.scrollTop = 0;
    release();
    host.classList.toggle("is-open", Boolean(source));
    if (!source) return;
    opener = source;
    source.setAttribute("aria-pressed", "true");
    if (isNarrow()) host.firstChild.focus();
  };
  const clear = () => {
    host.classList.remove("is-open");
    host.replaceChildren(el("p", { class: "panel-hint" }, "Select an item to see it here."));
  };
  clear();
  return { host, clear, close, show, showCard: (card, source = null) => show(itemPanel(card), source) };
}

export const countText = (cards) => plural(cards.length, "item");
