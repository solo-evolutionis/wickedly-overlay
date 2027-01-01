# Wickedly Overlay

A local Windows app: FastAPI and SQLite in `app/wicked_app`, plain JavaScript in `app/wicked_app/web`, and its own window through WebView2. `CONTEXT.md` lists the words that the screen, the documents and the code use.

## Rules

- Never change the game installation or the saves. Work on copies in `data/scratch`.
- Never read `AccountSettings` files. They hold sign-in tokens.
- Never put game files, pictures or fonts of the game, saves, Steam IDs or local paths in Git. `scripts/check_private.py` refuses them.
- The server listens on this PC only. It has no login.
- `CHANGELOG.md` holds checked changes only. Write them under `Not released yet`, in `New`, `Better` or `Fixed`.
- A merge to `main` makes the version by itself: `feat:` raises the second number, `fix:` and `perf:` the third, and `feat!:` the first. Never change the version by hand.
- Commits and titles of pull requests start with one of those words, or with `docs:`, `test:`, `refactor:`, `ci:` or `chore:` when nothing changes for the player. The title takes the word of its largest change, because a squash merge can make it the only commit.

## Checks

```powershell
uv run python -m pytest tests -q
uv run python scripts/smoke.py
uv run python scripts/check_private.py
```
