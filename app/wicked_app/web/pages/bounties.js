import { activityLine, adviceFor, byRoll, rarityRank, slot } from "../card.js";
import { el, plural } from "../dom.js";

const isUseful = (card) => Boolean(adviceFor(card)) || card.effects.length > 0;
const isWanted = (card) => (adviceFor(card) ? 1 : 0);
const byUse = (left, right) => isWanted(right) - isWanted(left) || rarityRank(right) - rarityRank(left) || byRoll(left, right);

export function groupByActivity(cards) {
  return [...Map.groupBy(cards, (card) => card.activity.id).values()]
    .map((rewards) => ({
      ...rewards[0].activity,
      useful: rewards.filter(isUseful).sort(byUse),
      rest: rewards.filter((card) => !isUseful(card)),
    }))
    .sort(byActivityUse);
}

function byActivityUse(left, right) {
  const wanted = (activity) => activity.useful.filter(isWanted).length;
  const best = (activity, value) => Math.max(-1, ...activity.useful.map(value));
  return (
    wanted(right) - wanted(left) ||
    best(right, rarityRank) - best(left, rarityRank) ||
    best(right, (card) => card.roll ?? -1) - best(left, (card) => card.roll ?? -1) ||
    left.name.localeCompare(right.name)
  );
}

export function activeText(activities) {
  const count = (kind) => activities.filter((activity) => activity.kind === kind).length;
  const counts = [count("bounty") && plural(count("bounty"), "bounty", "bounties"), count("challenge") && plural(count("challenge"), "challenge")].filter(Boolean);
  return `${counts.join(" and ")} ${activities.length === 1 ? "is" : "are"} active now.`;
}

function rewardNames(cards) {
  const quantities = new Map();
  for (const card of cards) quantities.set(card.name, (quantities.get(card.name) ?? 0) + card.quantity);
  return [...quantities].map(([name, quantity]) => (quantity > 1 ? `${quantity} ${name}` : name)).join(", ");
}

function activityHead(activity, heading) {
  return el(
    "div",
    { class: "activity-head" },
    slot({ name: activity.name, image: activity.picture }, "slot-activity"),
    el("div", {}, el(heading, {}, activity.name), el("p", { class: "item-kind" }, activityLine(activity))),
  );
}

export function activitySections(activities, rows) {
  const useful = activities.filter((activity) => activity.useful.length);
  const plain = activities.filter((activity) => !activity.useful.length);
  return [
    ...useful.map((activity) =>
      el(
        "section",
        { class: "group" },
        activityHead(activity, "h2"),
        rows(activity.useful),
        activity.rest.length > 0 && el("p", { class: "group-note" }, `Also: ${rewardNames(activity.rest)}`),
      ),
    ),
    plain.length > 0 &&
      el(
        "section",
        { class: "group" },
        el("h2", {}, "Nothing enchanted"),
        el("ul", { class: "activities" }, plain.map((activity) => el("li", {}, activityHead(activity, "h3"), el("p", {}, rewardNames(activity.rest))))),
      ),
  ].filter(Boolean);
}
