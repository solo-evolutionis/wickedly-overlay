import { el } from "../dom.js";

function check(state, title, detail) {
  const word = { done: "Found", busy: "Busy", missing: "Missing", waiting: "Waiting" }[state];
  return el("li", { class: `start-step is-${state}` }, el("strong", {}, title), el("span", { class: "start-word" }, word), el("p", {}, detail));
}

function gameCheck({ status, updates }) {
  if (!status.gameBuild) return check("missing", "Game", `No Rest for the Wicked was not found in your Steam folders. Install it with Steam, then start this app again. The app looked in ${status.gameInstall}.`);
  if (updates.task === "game") return check("busy", "Game", `The app copies names, values and pictures from your game. This takes about half a minute, once per game update. ${updates.progress}`);
  if (!status.catalogueBuild) return check("waiting", "Game", updates.error || "The app reads your game in a moment. While Steam updates the game, it waits until Steam is done.");
  return check("done", "Game", `Game build ${status.gameBuild} is read.`);
}

function saveCheck({ saves, status }) {
  const { characterPath, realmPath } = saves?.selected ?? {};
  if (!characterPath && !realmPath) return check("missing", "Save", "Start the game and load your character. Your items appear here by themselves.");
  return check(status.catalogueBuild ? "busy" : "waiting", "Save", status.catalogueBuild ? "Your save is found. The app reads it now." : "Your save is found. The app reads it after the game.");
}

export function startPage(store) {
  const { overlay } = store.status;
  return el(
    "div",
    { class: "empty" },
    el("h2", {}, "Getting ready"),
    el(
      "ul",
      { class: "start-steps" },
      gameCheck(store),
      saveCheck(store),
      overlay.possible && check(overlay.edge ? "done" : "missing", "Microsoft Edge", overlay.edge ? "Edge draws the cards over the game." : "Install Edge to see cards over the game. The rest of the app works without it."),
    ),
  );
}
