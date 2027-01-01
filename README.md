# Wickedly Overlay

A companion app for *No Rest for the Wicked* on Windows. It reads your save and shows what you own, how good the rolls are, what to buy or trade, and what your build still needs. Cards over the game show useful pickups.

![The list of your items with the strength of each roll](docs/items.png)

This is an unofficial fan project. It is not connected to Moon Studios. It only reads the game and your save, and never changes them. Use it at your own risk.

This repository contains no game files. The app reads names, values and pictures from your own installed game and keeps them on your PC. The pictures on this page therefore show letters where the app shows the pictures of the game.

## Install

You need the game from Steam, Windows 10 or 11, and access to this repository on GitHub.

1. Download `install.ps1` from this repository.
2. Open PowerShell in the folder of that file and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

The script installs Git and [uv](https://docs.astral.sh/uv/) when they are missing, adds WebView2 when Windows does not have it, downloads the app to `%LOCALAPPDATA%\WickedlyOverlay`, and puts `Wickedly Overlay` on your desktop. GitHub can ask you to sign in once.

## Use

Start `Wickedly Overlay` from your desktop. The first start reads your game, which takes about half a minute.

When you close the window, the app stays in the tray next to the clock, so the cards over the game still work. Click the icon to open the window again. Right-click it and choose `Quit` to stop the app.

- **F7**: what to buy and trade, per merchant.
- **F8**: what your active build still needs, and what you can get now.
- **F9**: how good the item is that you look at.
- **In a shop**: a list shows what is worth a look, and marks on the items say what to do with them. This goes by itself.
- **In the inventory, a chest and Buyback**: the same marks, also at the wanted lines in the details of an item.

![A card for one item, with each roll in its range](docs/card.png)

## Update

The app looks for a new version when it starts. Go to `Settings`, `This app`, and choose `Update`. Your items, builds and settings stay.

## Your data

Everything stays on your PC in the `data` folder of the app. The app has no account and sends nothing. It uses the internet only to get its own updates from GitHub.

## Settings for special cases

| Variable | Use |
|---|---|
| `WICKED_GAME_INSTALL` | Folder of the game, when Steam does not know it |
| `WICKED_SAVE_ROOT` | Folder of the saves |
| `WICKED_APP_DATA_ROOT` | Folder for the data of the app |

## For developers

```powershell
uv sync
uv run python scripts/run.py --open
```

`AGENTS.md` has the rules and the checks, and `CONTEXT.md` the words that the app uses.

## Licence

[MIT](LICENSE)
