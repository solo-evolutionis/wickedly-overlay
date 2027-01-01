"""Make the next version from the commits since the last one: its number, its part of the changelog and its tag."""
import re
import subprocess
import sys
from datetime import date
from pathlib import Path


WAITING = "## Not released yet"
COMMIT = re.compile(r"(?P<kind>[a-z]+)(\([^)]*\))?(?P<breaking>!)?: (?P<text>.+)")
SMALL_KINDS = {"fix", "perf"}


def next_version(version: str, commits: list[str]) -> str | None:
    """A breaking change, a feature or a fix raises the first, second or third number. Other commits make no version."""
    major, minor, patch = (int(number) for number in version.split("."))
    found = [match for commit in commits if (match := COMMIT.match(commit))]
    kinds = {match["kind"] for match in found}
    if any(match["breaking"] for match in found) or any("\nBREAKING CHANGE: " in commit for commit in commits):
        return f"{major + 1}.0.0"
    if "feat" in kinds:
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}" if kinds & SMALL_KINDS else None


def release_changelog(changelog: str, version: str, day: str, commits: list[str]) -> tuple[str, str]:
    """Move the waiting changes to their version. Without any, the titles of the commits tell what changed."""
    before, waiting, after = changelog.partition(f"{WAITING}\n")
    if waiting == "":
        raise ValueError(f"CHANGELOG.md has no '{WAITING}'.")
    changes, heading, older = after.partition("\n## ")
    notes = changes.strip() or "\n".join(f"- {text[0].upper()}{text[1:]}." for text in _titles(commits))
    return f"{before}{WAITING}\n\n## {version} ({day})\n\n{notes}\n{heading}{older}", notes


def set_version(text: str, version: str) -> str:
    """Change the version of this app in pyproject.toml or uv.lock, and no other version."""
    changed, count = re.subn(
        r'(name = "wickedly-overlay"\n(?:description = .*\n)?version = ")[^"]+', rf"\g<1>{version}", text, count=1
    )
    if count == 0:
        raise ValueError("The version of the app was not found.")
    return changed


def _titles(commits: list[str]) -> list[str]:
    found = [match for commit in commits if (match := COMMIT.match(commit))]
    return [match["text"] for match in found if match["breaking"] or match["kind"] in {"feat", *SMALL_KINDS}]


def _git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], capture_output=True, check=True, encoding="utf-8").stdout.strip()


def _change(name: str, change) -> None:
    path = Path(name)
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")


def main(notes_file: str) -> None:
    last = _git("describe", "--tags", "--abbrev=0", "--match", "v*")
    commits = [commit.strip() for commit in _git("log", "--no-merges", "--format=%B%x00", f"{last}..HEAD").split("\0")]
    version = next_version(last.removeprefix("v"), commits)
    if version is None:
        print(f"Nothing to release since {last}.", file=sys.stderr)
        return
    changelog = Path("CHANGELOG.md")
    text, notes = release_changelog(changelog.read_text(encoding="utf-8"), version, date.today().isoformat(), commits)
    changelog.write_text(text, encoding="utf-8", newline="\n")
    for name in ("pyproject.toml", "uv.lock"):
        _change(name, lambda old: set_version(old, version))
    Path(notes_file).write_text(notes, encoding="utf-8")
    print(f"v{version}")


if __name__ == "__main__":
    main(sys.argv[1])
