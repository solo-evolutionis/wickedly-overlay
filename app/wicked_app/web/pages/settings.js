import { el, picker, plural } from "../dom.js";
import { post, request, store } from "../store.js";
import { importLatest, runTask, tell } from "../main.js";

const when = (seconds) => new Date(seconds * 1000).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });

const wait = (seconds) => new Promise((resolve) => setTimeout(resolve, seconds * 1000));

async function installUpdate(version) {
  const { restarts } = await post("/api/app/update");
  if (!restarts) return "The new version is installed. Stop the app and start it again.";
  for (let tries = 0; tries < 100; tries += 1) {
    await wait(3);
    const app = await request("/api/app").catch(() => null);
    if (app && app.version !== version) location.reload();
  }
  throw new Error("The app did not start again. Start it from your desktop.");
}

function versionLine({ blocked, checked, newer, error }) {
  if (blocked || error) return blocked || error;
  if (!checked) return "The app has not looked for a new version yet.";
  return newer ? `${plural(newer, "change is", "changes are")} ready to install.` : "This is the newest version.";
}

async function showVersion(section, button) {
  const app = await request("/api/app");
  section.append(
    ...[
      el("p", {}, `Version ${app.version}. ${versionLine(app)}`),
      app.newer > 0 && el("ul", { class: "changes" }, app.changes.map((change) => el("li", {}, change))),
      app.newer > app.changes.length && el("p", { class: "group-note" }, `And ${app.newer - app.changes.length} more.`),
      !app.blocked &&
        (app.newer
          ? button("Update", "Updating", () => installUpdate(app.version))
          : button("Look for a new version", "Looking", async () => {
              const { error } = await post("/api/app/check");
              if (error) throw new Error(error);
              return "The app looked for a new version.";
            })),
      el("p", { class: "group-note" }, "The app asks GitHub for a new version when it starts. Your items, builds and settings stay."),
    ].filter(Boolean),
  );
}

async function readGame() {
  const result = await post("/api/updates/game");
  return [`The game is read: ${plural(result.items, "record")}.`, ...result.warnings].join(" ");
}

export function renderSettings(main) {
  const { status, saves } = store;
  const chosen = { characterPath: saves?.selected.characterPath ?? "", realmPath: saves?.selected.realmPath ?? "" };
  const savePicker = (label, kind, key) => {
    const options = (saves?.candidates ?? []).filter((save) => save.kind === kind).map((save) => [save.path, `${save.displayName}, ${when(save.modifiedAt)}`]);
    const field = picker(label, options.length ? options : [["", "None found"]], (value) => { chosen[key] = value; });
    if (chosen[key]) field.querySelector("select").value = chosen[key];
    return field;
  };
  const hasChoice = ["character", "realm"].some((kind) => (saves?.candidates ?? []).filter((save) => save.kind === kind).length > 1);
  const files = el("input", { type: "file", accept: ".cerimal", multiple: true });
  const importWith = (task) => async () => {
    const result = await task();
    return ["The save is read.", ...(result.warnings ?? [])].join(" ");
  };
  const button = (label, busy, task) => el("button", { type: "button", class: "button", onclick: (event) => runTask(event.currentTarget, busy, task) }, label);
  const overlaySwitch = (option, isOn, name) =>
    button(isOn ? "Turn off" : "Turn on", "Saving", async () => {
      await post("/api/overlay", { option, on: !isOn });
      return `${name} ${["pickup-cards", "shop-highlights"].includes(option) ? "are" : "is"} ${isOn ? "off" : "on"}.`;
    });

  const reasonSwitch = ({ option, label, on }) => {
    const box = el("input", { type: "checkbox", checked: on });
    box.addEventListener("change", async () => {
      try {
        status.overlay = await post("/api/overlay", { option, on: box.checked });
        store.highlights = await request("/api/highlights");
        tell(`${label}: ${box.checked ? "on" : "off"}.`);
      } catch (error) {
        box.checked = !box.checked;
        tell(`The switch was not saved. ${error.message}`, true);
      }
    });
    return el("label", { class: "switch" }, box, label);
  };

  const version = el("section", { class: "group" }, el("h2", {}, "This app"));
  showVersion(version, button).catch((error) => version.append(el("p", { class: "group-error" }, error.message)));

  main.replaceChildren(
    el(
      "section",
      { class: "settings" },
      el("h1", {}, "Settings"),
      el(
        "section",
        { class: "group" },
        el("h2", {}, "Game"),
        el("p", {}, gameLine(status)),
        button("Read the game", "Reading, about half a minute", readGame),
        el("p", { class: "group-note" }, "The app does this by itself after a game update. It copies names, values and pictures from your installed game to this PC."),
      ),
      el(
        "section",
        { class: "group" },
        el("h2", {}, "Your save"),
        el("p", {}, saveLine(saves)),
        button("Read save", "Reading", importLatest),
        el("p", { class: "group-note" }, "The app follows your newest save while you play. The game saves about every 20 seconds. The app never changes the save."),
        el(
          "details",
          { class: "later" },
          el("summary", {}, "Use another save"),
          hasChoice
            ? [
                el("div", { class: "filters" }, savePicker("Character", "character", "characterPath"), savePicker("Realm", "realm", "realmPath")),
                button("Read these saves", "Reading", importWith(() => post("/api/imports/select", chosen))),
              ]
            : null,
          el("label", { class: "field" }, el("span", {}, "Character and realm files (.cerimal)"), files),
          button(
            "Read these files",
            "Reading",
            importWith(() => {
              if (!files.files.length) throw new Error("Choose at least one save file first.");
              const form = new FormData();
              for (const file of files.files) form.append("files", file);
              return request("/api/imports/manual", { method: "POST", body: form });
            }),
          ),
        ),
      ),
      version,
      status.overlay.possible &&
        el(
          "section",
          { class: "group" },
          el("h2", {}, "Cards over the game"),
          el("p", {}, status.overlay.pickupCards.on ? "On. A card appears over the game when you pick up something useful." : "Off."),
          status.overlay.pickupCards.error && el("p", { class: "group-error" }, status.overlay.pickupCards.error),
          el(
            "div",
            { class: "group-buttons" },
            overlaySwitch("pickup-cards", status.overlay.pickupCards.on, "Cards over the game"),
            button("Show an example", "Starting", async () => {
              await post("/api/overlay/example");
              return "Go to the game within a minute. The example appears at the right side.";
            }),
          ),
          el("h3", {}, "What is worth a look"),
          el("div", { class: "switches" }, status.overlay.highlights.map(reasonSwitch)),
          el("p", { class: "group-note" }, `The same reasons count for what shops sell, in Next stop and in the shop list. ${cardRule()}`),
        ),
      status.overlay.possible &&
        el(
          "section",
          { class: "group" },
          el("h2", {}, "Item card over the game"),
          el("p", {}, status.overlay.itemCard.on ? "On. In the game, open the details of an item and press F9. The card stays and follows you to the next item. Press F9 again to close it." : "Off."),
          status.overlay.itemCard.error && el("p", { class: "group-error" }, status.overlay.itemCard.error),
          overlaySwitch("item-card", status.overlay.itemCard.on, "The item card"),
          el("p", { class: "group-note" }, "While the card is open, the app reads the item name from pictures of the game window, a few times a second. It does not save the pictures. An item that you just picked up can be shown after the next save."),
        ),
      status.overlay.possible &&
        el(
          "section",
          { class: "group" },
          el("h2", {}, "Shop list over the game"),
          el("p", {}, status.overlay.shopList.on ? "On. In the game, press F7 or push both sticks of the controller in together. Do it again to close the list." : "Off."),
          status.overlay.shopList.error && el("p", { class: "group-error" }, status.overlay.shopList.error),
          overlaySwitch("shop-list", status.overlay.shopList.on, "The shop list"),
          el("p", { class: "group-note" }, "The list shows what to buy and trade, per merchant. It follows your save, so a trade that you just made can stay in the list for half a minute."),
        ),
      status.overlay.possible &&
        el(
          "section",
          { class: "group" },
          el("h2", {}, "Build list over the game"),
          el("p", {}, status.overlay.buildList.on ? "On. In the game, press F8. Press F8 again to close the list." : "Off."),
          status.overlay.buildList.error && el("p", { class: "group-error" }, status.overlay.buildList.error),
          overlaySwitch("build-list", status.overlay.buildList.on, "The build list"),
          el("p", { class: "group-note" }, "The list shows what your active build still needs, and what you can get now. It uses the same place as the shop list, so opening one closes the other."),
        ),
      status.overlay.possible &&
        el(
          "section",
          { class: "group" },
          el("h2", {}, "Highlights in the shop"),
          el("p", {}, status.overlay.shopHighlights.on ? "On. When you trade with a merchant in the game, a list next to the shop shows what is worth a look, and why. The items get a gold frame." : "Off."),
          status.overlay.shopHighlights.error && el("p", { class: "group-error" }, status.overlay.shopHighlights.error),
          overlaySwitch("shop-highlights", status.overlay.shopHighlights.on, "Highlights in the shop"),
          el("p", { class: "group-note" }, "While you play, the app looks once a second if you are in a shop. It reads a small part of the game window and does not save the pictures. It needs a 16:9 screen. Items that look the same both get a frame, so check the enchantment. An item that you just bought can stay in the list until the next save."),
        ),
      el(
        "section",
        { class: "group" },
        el("h2", {}, "Folders"),
        el(
          "dl",
          { class: "folders" },
          [["Game", status.gameInstall], ["Saves", status.saveRoot ?? "Not found"], ["App data", status.dataRoot]].map(([name, path]) => [el("dt", {}, name), el("dd", {}, path)]),
        ),
      ),
    ),
  );
}

function cardRule() {
  const late = "The game saves about every 20 seconds, so a card can come half a minute after the pickup.";
  return store.builds.advice ? late : `You have no active build, so the two build reasons do nothing yet. ${late}`;
}

function gameLine({ gameBuild, catalogueBuild }) {
  if (!gameBuild) return "The installed game was not found.";
  if (!catalogueBuild) return `Game build ${gameBuild} is installed. The app has not read it yet.`;
  return catalogueBuild === gameBuild ? `Up to date with game build ${gameBuild}.` : `Game build ${gameBuild} is installed, but the app has read build ${catalogueBuild}.`;
}

function saveLine(saves) {
  const found = (path) => saves?.candidates.find((save) => save.path === path);
  const character = found(saves?.selected.characterPath);
  const realm = found(saves?.selected.realmPath);
  if (!character && !realm) return "No save was found in the save folder. Start the game once, then reload this page.";
  return ["Found", [character && `${character.displayName} (character)`, realm && `${realm.displayName} (realm)`].filter(Boolean).join(" and "), `saved ${when((character ?? realm).modifiedAt)}.`].join(" ");
}
