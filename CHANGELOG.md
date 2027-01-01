# Changelog

## Not released yet

## 1.1.1 (2027-01-01)

### Fixed

- Everyone can install the app now. The steps and the messages no longer ask for access on GitHub.

## 1.1.0 (2027-01-01)

### New

- When you trade with a merchant in the game, a list next to the shop shows what is worth a look there, and why. Those items get a gold frame. The Settings page has a switch for it.
- **F8** shows the list of your active build over the game: what you can get now, what is still missing and what is ready. The Settings page has a switch for it.
- **Builds**, **New build** can read a No Muffins for the Wicked planner link. Paste it, check the items, enchantments, gems, runes and traits, and save. A link to their builds is next to it, and opens in your browser.
- A build can have traits. The build page shows which ones you have unlocked, and what the others cost.
- **Bounties and challenges** shows the rewards per bounty or challenge, with its name, picture, area or goal. It lists only the ones that are active now, with all their items.
- A new highlight reason: a higher item level than what you wear.
- Every shopkeeper has a real face, taken from the map of the game. The app reads the game once more by itself for this.

### Better

- The card of the item that you look at is now on **F9**. It was on F8.
- **Next stop** and the F7 list use your highlight reasons for what shops sell, such as a high roll or better than what you wear.
- **Next stop** says first when no shop or reward has anything for your build.
- The lists over the game follow at once when you save, choose or delete a build.
- **Builds** shows enchantments without a donor together, with the reason once.
- An item of a build can be of any rarity.
- A save that the app cannot read gives a clear message instead of guesses.
- Cards over the game are ready about six times as fast. The app draws them itself, and starts Microsoft Edge only when that fails.
- The app reads a new save about three times as fast.
- The app starts about two seconds faster, and its database is less than a third of the size.
- The app keeps one copy of each save that it reads. Before, old copies stayed in the data folder.

### Fixed

- **Builds** counts only what the build asks for. "Any helmet" was ready as soon as you wore one.
- My items shows only what your save really lists. Items that you do not have, such as gems from the log of past events, are gone and no longer count in "You own".
- Every enchantment shows the text that the game links to it. Some of them, such as "Deal Damage on Block", had the text of another one.
- Enchantment names show an X for each number, such as "Gain Taint for X seconds". Before, they said "Gain Taint for seconds".

## 1.0.0 (2026-12-28)

The first version of Wickedly Overlay.

- **Next stop**: what to buy, trade, keep or use as a donor, per shop that you have met.
- **My items**: everything in your save with the strength of each roll, including perfect rolls and the best roll at an item level.
- **Builds**: what your build wants and what you still need for it.
- **Database**: every item and enchantment of your installed game.
- **Cards over the game**: new useful items after a pickup, F7 for shops and F8 for the item that you look at.
- Its own window with a tray icon, an installer, and updates from the Settings page.
