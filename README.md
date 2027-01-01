# Wickedly Overlay

[![Latest version](https://img.shields.io/github/v/release/solo-evolutionis/wickedly-overlay?label=version)](https://github.com/solo-evolutionis/wickedly-overlay/releases/latest)
[![Tests](https://github.com/solo-evolutionis/wickedly-overlay/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/solo-evolutionis/wickedly-overlay/actions/workflows/tests.yml)

**Know what to buy, keep and look for next in *No Rest for the Wicked*, without leaving the game.**

The app reads your own save. It knows your items, your rolls, your shops and your build, so its advice is about your character and not about a general list. You see it over the game, or in a window next to it.

![Three lists over the game: F7 shows what each shop has for you, F8 what your build still needs, and F9 how good one item is](docs/over-the-game.png)

*On your PC you see the pictures and letters of the game here. They belong to Moon Studios, so this page shows plain letters.*

## What it answers

| Your question | Where you find the answer |
|---|---|
| Is this drop any good? | Each enchantment shows its roll, the best roll at that item level and the best in the game. |
| Which shop is worth a visit? | **Next stop** lists the shops that you have met, with what they sell now. It also has trades, active bounties and challenges, and what you sold. |
| What does my build still need? | **Builds** starts with your next steps, and says where missing items come from. It compares your build with everything that you own. Make one yourself, or paste a planner link of [No Muffins for the Wicked](https://nomuffinsforthewicked.com). |
| Can I use the enchantment of this item? | The app names the donors for your build, and says what it costs to move an enchantment. |
| What exists at all? | **Database** has every item and enchantment of your installed game. |

![Next stop: Mira and Meri have four items for the build, and the other shops are listed with what they have](docs/next-stop.png)

## Install

You need Windows 10 or 11 and the game from Steam. Open PowerShell and run:

```powershell
irm https://raw.githubusercontent.com/solo-evolutionis/wickedly-overlay/main/install.ps1 | iex
```

Then start **Wickedly Overlay** from your desktop. The first start reads your game, which takes about half a minute. Load your character once, and your items appear by themselves.

<details>
<summary>What the command does</summary>

[`install.ps1`](install.ps1) is short, so you can read it first. It:

- installs [Git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/) with `winget`, if you do not have them, and WebView2 if Windows does not have it
- downloads the app to `%LOCALAPPDATA%\WickedlyOverlay`, with its own Python
- puts a shortcut on your desktop

Run it again to repair the app.

</details>

## Over the game

| Key | What you see |
|---|---|
| **F7**, or both sticks of a controller pressed in | What to buy and trade, per merchant |
| **F8** | What your build still needs, and what you can get now |
| **F9** | How good the item is that you look at |

Press the key again to close it. Three things come by themselves:

- **You pick up something useful**: a card says what it is and why.
- **You trade with a merchant**: a list shows what is worth a look there.
- **You look at items**: marks say what to wear, use as a donor or take a gem from. They are in shops, your inventory and chests, and at the wanted enchantments of an item. This needs a 16:9 screen.

You choose in **Settings** what shows and what counts as useful. When you close the window, the app stays next to the clock, so this still works. Right-click its icon and choose **Quit** to stop it.

The app is in English. To read the screen, it needs the game in English too.

## Your game and your data

- **It only reads.** The app never changes the game or your saves. It reads the files of the game, a copy of your save and pictures of the game window. It does not touch the memory of the game and does not press keys for you.
- **Your data stays on your PC.** There is no account, and the app sends nothing about you. It uses the internet only for its own updates: the app from GitHub, and the Python packages that it needs from PyPI.
- **It is unofficial.** This is a fan project, not connected to Moon Studios. Use it at your own risk.
- **No game files are in this repository.** The app takes names, values and pictures from your own installed game.

## Update or remove

The app looks for a new version when it starts. Choose **Update** in **Settings**. Your items, builds and settings stay. The [changelog](CHANGELOG.md) says what is new.

To remove the app, quit it, and delete `%LOCALAPPDATA%\WickedlyOverlay` and the shortcut. Your builds are in that folder too.

## Something is wrong?

[Open an issue](https://github.com/solo-evolutionis/wickedly-overlay/issues) and say what you did, what you saw and what you expected. If the app stopped, `data\app.log` in its folder has the details. Read it before you share it, because it can have the name of your Windows user. Do not add your save: the name of the file has your Steam ID.

<details>
<summary>The game or the saves are in another folder</summary>

Set one of these environment variables, and start the app again.

| Variable | Use |
|---|---|
| `WICKED_GAME_INSTALL` | Folder of the game, when Steam does not know it |
| `WICKED_SAVE_ROOT` | Folder of the saves |
| `WICKED_APP_DATA_ROOT` | Folder for the data of the app |

</details>

## Help to build it

The app is Python with FastAPI and SQLite, and plain JavaScript without a build step.

```powershell
git clone https://github.com/solo-evolutionis/wickedly-overlay.git
cd wickedly-overlay
uv sync
uv run python scripts/run.py --open
```

Pull requests are welcome. For a large change, open an issue first.

- [AGENTS.md](AGENTS.md) has the rules and the checks to run, and [CONTEXT.md](CONTEXT.md) the words that the app uses.
- Start the title with the kind of change, such as `feat:` or `fix:`. The version number follows from it.
- Never add game files, pictures of the game, saves or Steam IDs. A check refuses most of them.
- The tests of a pull request start after the owner allows them.

## Licence

[MIT](LICENSE)
