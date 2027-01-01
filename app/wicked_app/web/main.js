import { emptyState, el } from "./dom.js";
import { isInUse, keepPlace, readPlace, restorePlace } from "./keep-place.js";
import { loadStore, post, request, store } from "./store.js";
import { renderNextStop } from "./pages/next-stop.js";
import { renderMyItems } from "./pages/my-items.js";
import { renderBuilds } from "./pages/builds.js";
import { renderDatabase } from "./pages/database.js";
import { renderSettings } from "./pages/settings.js";
import { startPage } from "./pages/start.js";

const PAGES = { next: renderNextStop, items: renderMyItems, builds: renderBuilds, database: renderDatabase, settings: renderSettings };
const NEEDS_SAVE = new Set(["next", "items"]);
const KEEPS_PLACE = new Set(["next", "items", "database"]);
const main = document.getElementById("main");
const notice = document.getElementById("notice");
const LOOK_EVERY = 3_000;

function savedAgo() {
  const minutes = Math.round((Date.now() / 1000 - store.save.savedAt) / 60);
  if (minutes < 1) return "saved less than a minute ago";
  if (minutes < 60) return `saved ${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `saved ${hours} h ago` : `saved ${Math.round(hours / 24)} days ago`;
}

export const refreshHeader = () => showSaveAge();

function showSaveAge() {
  const age = store.updates.task === "game" ? "Reading the game" : store.save ? savedAgo() : "No save read yet";
  document.getElementById("save-age").textContent = [store.save && store.character, age].filter(Boolean).join(", ");
  const build = store.builds.builds.find((entry) => entry.active);
  const buildLink = document.getElementById("active-build");
  buildLink.hidden = !build;
  buildLink.textContent = build ? `${build.name}: ${store.builds.advice.done} of ${store.builds.advice.total}` : "";
}

export function tell(message, isError = false) {
  notice.textContent = message;
  notice.hidden = !message;
  notice.classList.toggle("is-error", isError);
}

export async function runTask(button, busyText, task) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = busyText;
  try {
    const message = await task();
    await loadAll();
    loadError = "";
    renderPage();
    tell(message);
  } catch (error) {
    tell(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

let loadError = "";
let shownVersion = null;
let isRedrawWaiting = false;
let shownPage = "";
const places = new Map();

export const importLatest = async () => {
  if (!store.status.catalogueBuild) throw new Error("The app is still reading the game. Try again in a minute.");
  const result = await post("/api/imports/auto");
  return ["Your save is up to date.", ...(result.warnings ?? [])].join(" ");
};

const shownData = () => JSON.stringify([store.items, store.builds, store.status.catalogueBuild, store.status.gameArt]);

async function loadAll() {
  const { version } = await request("/api/updates");
  await loadStore();
  await loadCharacter();
  shownVersion = version;
}

async function look() {
  const before = store.updates;
  store.updates = await request("/api/updates");
  const { version, task, progress, error } = store.updates;
  if (version !== shownVersion) {
    const old = shownData();
    await loadAll();
    if (loadError || old !== shownData()) isRedrawWaiting = true;
    if (loadError) tell("");
    loadError = "";
  }
  if ((task !== before.task || progress !== before.progress) && !store.items.length) isRedrawWaiting = true;
  if (error !== before.error) tell(error, Boolean(error));
  if (isRedrawWaiting && !isInUse()) {
    isRedrawWaiting = false;
    await keepPlace(renderPage);
  }
  showSaveAge();
}

async function keepLooking() {
  try {
    await look();
  } catch (error) {
    shownVersion = null;
    loadError ||= store.items.length ? "" : error.message;
    document.getElementById("save-age").textContent = error instanceof TypeError ? "The app is not running" : error.message;
  }
  setTimeout(keepLooking, LOOK_EVERY);
}

async function loadCharacter() {
  const saves = await request("/api/saves/candidates").catch(() => null);
  const selected = saves?.candidates.find((save) => save.path === saves.selected.characterPath);
  store.character = selected?.displayName ?? "";
  store.saves = saves;
  showSaveAge();
}

function renderPage() {
  const [name, ...rest] = decodeURIComponent(location.hash.slice(1)).split("/");
  if (name === "main") return;
  const page = PAGES[name] ? name : "next";
  for (const link of document.querySelectorAll(".tabs a")) {
    if (link.hash === `#${page}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  shownPage = page;
  main.className = `page-${page}`;
  main.scrollTop = 0;
  if (loadError) {
    main.replaceChildren(emptyState("The app could not load your items", loadError));
    return;
  }
  if (NEEDS_SAVE.has(page) && !store.items.length) {
    main.replaceChildren(startPage(store));
    return;
  }
  return PAGES[page](main, rest.join("/"));
}

async function changePage() {
  const left = shownPage;
  if (KEEPS_PLACE.has(left)) places.set(left, readPlace());
  const isPlaceInLink = location.hash.includes("/");
  const drawing = renderPage();
  const place = shownPage === left || isPlaceInLink ? null : places.get(shownPage);
  await drawing;
  if (place) restorePlace(place);
}

addEventListener("hashchange", () => {
  tell("");
  isRedrawWaiting = false;
  changePage();
});
main.replaceChildren(el("p", { class: "loading" }, "Loading your items"));
try {
  store.updates = await request("/api/updates");
  await loadAll();
  renderPage();
  const [warning] = store.status.warnings ?? [];
  if (store.updates.error) tell(store.updates.error, true);
  else if (warning) tell(warning);
} catch (error) {
  loadError = `${error.message} Then reload this page.`;
  renderPage();
}
setTimeout(keepLooking, LOOK_EVERY);
