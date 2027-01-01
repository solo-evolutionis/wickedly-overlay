export const store = { items: [], pictures: {}, save: null, status: {}, character: "", lookup: null, builds: { builds: [], classes: [], advice: null, answers: {}, donors: {} }, updates: { version: 0, task: "", error: "" } };

const NEW_FOR_SECONDS = 30 * 60;
export const isNew = (card) => card.newAt !== null && store.save.savedAt - card.newAt < NEW_FOR_SECONDS;

export async function request(path, options = {}) {
  const response = await fetch(path, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 404 && payload.detail === "Not Found") {
      throw new Error("An older version of the app is still running. Stop it and start it again.");
    }
    const detail = typeof payload.detail === "string" ? payload.detail : `The app answered with error ${response.status}.`;
    throw new Error(detail);
  }
  return payload;
}

export const post = (path, body) =>
  request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

export async function loadStore() {
  const status = await request("/api/status");
  const [player, builds] = await Promise.all([request("/api/player-items"), request("/api/builds")]);
  Object.assign(store, { items: player.items, pictures: player.pictures, save: player.save, status, builds, lookup: null });
  document.body.classList.toggle("game-art", status.gameArt);
}

export async function loadLookup() {
  store.lookup ??= await request("/api/lookup");
  return store.lookup;
}
