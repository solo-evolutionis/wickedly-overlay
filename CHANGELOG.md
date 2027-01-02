# Changelog

## Not released yet

## 1.3.0 (2027-01-02)

### New

- **Weapons that earn your traits**: **Builds** says for each class of your build which weapon to use, how many points you have and how many you need. It takes the weapon that you can have first, not the one with the most damage. The step to earn points names that weapon too. The app reads the game once more by itself for this.
- **Where Finley is**: once you have saved Finley, the app reads the place from your last save. It is at every trade with Finley: in the next steps, in **Builds** and in **Next stop**.

### Better

- **Builds** has one block per item, with its picture, also when you do not have the item yet. **Gems**, **Enchantments** and **Runes** each have their own list, and a gem says what it does.
- **Builds** counts the gem slots of your item. It shows the gems that fit, and says for which gems there is no slot. When another gem is in the slot, it says how to take it out and if that destroys the item.
- **F8** shows the same: the gems with their pictures, the slots of each item and which gem has to come out. What you have comes first. At the bottom is the weapon for your next trait.
- The enchantments and runes of a legendary are no tasks any more, because you cannot change them.

## 1.2.0 (2027-01-01)

### New

- **Next steps**: **F8**, **Builds** and **Next stop** start with at most three things to do for your build, such as a trade, a shop level or class points. What you can do now comes first. Each step says what to do, where, and for which item.
- A missing item, gem or rune of your build says where it comes from: a trade, a chest, a shop level, a class, a weapon or random loot. If the app does not know it, it says so. The app reads the game once more by itself for this.
- The best item to wear until you have the right one is next to the steps.
- **Marks**: while you trade, a mark on an item says what to do with it, in the stock and in your bag next to it. A tick is for an item to wear, a plus for a gem or rune of your build, a flame for a donor and a gem for an item with a gem to take out. In the stock, a golden line is for an item that is worth a look. An item that the app is not sure about gets no mark. The app reads the game once more by itself for this.
- The marks are also on your items in the inventory, in a chest and in **Buyback**. When you look at the details of an item, brackets and a sign stand at the enchantment or gem that your build wants. A tab of your bag that the app does not know gets no marks.
- The same signs are on the items in the app, and before the words in **F7**, **F8**, **F9** and the line of a pickup.
- An item shows the level that you need to wear it, when the app is sure of it. An item above your level says "Keep" and not "Wear".
- Everything over the game has a fixed place: lists at the left, the item card at the right, pickups at the bottom right. Nothing is higher than its place. What does not fit is counted.
- Both sticks of a controller step through the shops, your build and closed. A list that is off is left out.
- Each list shows the keys **F7**, **F8** and **F9** at the bottom, without the ones that are off.
- The app warns you before you take an item apart that another saved build of yours can use, and names that build.
- When a gem of your build is inside another item, the app says so, and if taking it out destroys that item.
- **F9** also explains rewards and items that you sold.

### Better

- Every item has one answer. **Next stop**, **My items**, **Builds** and the cards and lists over the game all show the same words for it.
- In a shop and in the inventory, **F7** and **F8** open at the right, so they do not cover your bag. In a chest there is no room for them, so they stay closed. In a shop, all lists make room while you compare an item. What you open with a key takes the place of the shop list, and the shop list returns when you close it.
- A pickup is one line per item with its name and answer, for 5 seconds. Before, it was a full card.
- **F7** and **F8** close by themselves after 30 seconds, but not in a shop or in the inventory.
- The window works from 420 pixels wide. Item names stay whole, and no page scrolls sideways. Below 1250 pixels, an item opens as a panel at the right, next to the list.
- **Next stop**, **My items** and **Database** keep your merchant, place, search and scroll position when you go to another page and come back.
- **Builds**: Save stays on the screen while you scroll. After you paste a planner link, the page says first how much it found and what it left out.
- In a shop, the marks are at the real place of the item, and they leave its level and number free. They replace the gold frames.
- Words that ask nothing of you, such as "Wait" and "Low roll", are quieter than words such as "Buy".
- **Settings** has one table for everything that the app shows over the game: the key, what it shows and the switch.

### Fixed

- An item that fits your build better than what you wear says "Wear", until you have the item that the build names. Before, it could say "Donor".
- An item that is the next thing to wear says "Wear" everywhere. Before, **F8** said "Wear" and **F9** said "Keep" for the same item.
- Legendaries, rings, worn items and plagued enchantments are never donors. **Find a donor** follows the same rules.
- **Builds** counts an enchantment, gem or rune as ready only when it is on an item that you own.
- A build can ask for the plagued enchantments of the game. Before, the list for a plagued item had old traits such as Durable, and a planner link lost its plagued enchantments. A drawback is no longer a wish. A saved build keeps what it has.
- The switches for the two build reasons now work in **Next stop** and the F7 list too. A donor in a shop follows the donor switch.
- Two items with the same name, such as the two Armor Shards, each have their own picture.
- Class traits have the name that the game shows, such as Suppress. Before, some had an old name from the game files, such as Rebuke. The app reads the game once more by itself for this.
- The app no longer reads its own cards when **F9** and the shop list look at the screen at the same time.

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
