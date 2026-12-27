"""Compare what dspace-angular, the web interface of DSpace, can do with what this app was checked against.

Usage: check_angular.py CLONE            prints the text for an issue, or nothing when there is nothing new
       check_angular.py CLONE --check    says what is missing in the file, or there for nothing
       check_angular.py --page           prints docs/compared.md

CLONE is a clone of https://github.com/DSpace/dspace-angular with its branches and the commit in the file. What the web
interface can do, and where this app does the same, is in .github/dspace-angular.toml.

It looks at what tells that there is something new to do, and not at each commit: the pages, the entries of the menus,
the permissions, what the menu of an item has, the steps of a submission, the decisions of a reviewer and the folders
where those parts are.
"""

import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any

FILE = Path(__file__).parent.parent / ".github" / "dspace-angular.toml"
URL = "https://github.com/DSpace/dspace-angular"
APP = "src/app"
# The folders where each folder is something that a person can do or see
PLACES = [
    *(APP, f"{APP}/shared", f"{APP}/item-page", f"{APP}/item-page/edit-item-page", f"{APP}/profile-page"),
    *(f"{APP}/item-page/simple", f"{APP}/item-page/bitstreams", f"{APP}/shared/search", f"{APP}/shared/dso-page"),
    f"{APP}/admin/admin-workflow-page/admin-workflow-search-results/actions/workspace-item",
    *(f"{APP}/admin", f"{APP}/access-control", f"{APP}/shared/mydspace-actions/claimed-task", f"{APP}/info"),
]
WANTED = re.compile(r"(-routes|-paths|-paths\.\w+|\.paths|\.menu|feature-id|sections-type|item-status\.\w+)\.ts$")
SPACE = re.compile(r"(?:\s|//[^\n]*|/\*.*?\*/)*", re.DOTALL)
TEXT = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`(?:[^`\\]|\\.)*`", re.DOTALL)
CONSTANT = re.compile(r"\bconst (\w+)(?:: string)? *= *((['\"`])[^\n]*?\3);")


def git(clone: str, *args: str) -> str:
    return subprocess.run(["git", "-C", clone, *args], check=True, capture_output=True, text=True).stdout


def newest_release_branch(clone: str) -> tuple[str, str]:
    """The branch of the highest DSpace version, such as dspace-10_x, and its commit."""
    refs = git(clone, "for-each-ref", "--format=%(refname:lstrip=3) %(objectname)", "refs/remotes/origin")
    branches = [ref.split() for ref in refs.splitlines()]
    versions = [(int(m[1]), name, commit) for name, commit in branches if (m := re.fullmatch(r"dspace-(\d+)_x", name))]
    _, name, commit = max(versions)
    return name, commit


class Source:
    """The TypeScript files of a commit."""

    def __init__(self, clone: str, commit: str):
        self.clone, self.commit = clone, commit
        self.followed: set[str] = set()
        self.names = git(clone, "ls-tree", "-r", "--name-only", commit, "--", "src").splitlines()
        wanted = [name for name in self.names if WANTED.search(name)]
        self.files = dict(zip(wanted, self.read(wanted), strict=True))
        texts = "\n".join(self.files.values())
        self.constants = {name: value[1:-1] for name, value, _ in CONSTANT.findall(texts)}

    def read(self, names: list[str]) -> Iterator[str]:
        asked = "".join(f"{self.commit}:{name}\n" for name in names).encode()
        answer = subprocess.run(
            ["git", "-C", self.clone, "cat-file", "--batch"], input=asked, check=True, capture_output=True
        ).stdout
        place = 0
        for _ in names:
            end = answer.index(b"\n", place)
            size = int(answer[place:end].split()[2])
            yield answer[end + 1 : end + 1 + size].decode()
            place = end + size + 2

    def text_of(self, expression: str) -> str:
        """What a path is, with its constants. The ones that can't be followed stay with their name."""
        expression = expression.strip()
        if TEXT.fullmatch(expression):
            return re.sub(r"\$\{(\w+)\}", lambda found: self.text_of(found[1]), expression[1:-1])
        return re.sub(r"\$\{(\w+)\}", lambda f: self.text_of(f[1]), self.constants.get(expression, f"<{expression}>"))


def parse(text: str, place: int) -> tuple[Any, int]:
    """A value of TypeScript: a list, a dictionary, or the text of any other expression."""
    place = SPACE.match(text, place).end()
    if text[place] == "[":
        found, place = [], SPACE.match(text, place + 1).end()
        while text[place] != "]":
            value, place = parse(text, place)
            found.append(value)
            place = SPACE.match(text, place).end()
            if text[place] == ",":
                place = SPACE.match(text, place + 1).end()
        return found, place + 1
    if text[place] == "{":
        fields, place = {}, SPACE.match(text, place + 1).end()
        while text[place] != "}":
            if name := re.compile(r"['\"]?([\w-]+)['\"]?\s*:").match(text, place):
                fields[name[1]], place = parse(text, name.end())
            else:
                # Such as ...others, or a method
                _, place = skip(text, place)
            place = SPACE.match(text, place).end()
            if text[place] == ",":
                place = SPACE.match(text, place + 1).end()
        return fields, place + 1
    return skip(text, place)


def skip(text: str, place: int) -> tuple[str, int]:
    """An expression, to the comma or the bracket that ends it."""
    start, depth = place, 0
    while place < len(text):
        if quoted := TEXT.match(text, place):
            place = quoted.end()
            continue
        letter = text[place]
        if letter in "([{":
            depth += 1
        elif letter in ")]}":
            if not depth:
                break
            depth -= 1
        elif letter in ",;" and not depth:
            break
        place += 1
    return text[start:place].strip(), place


def routes(source: Source, name: str = f"{APP}/app-routes.ts", before: str = "") -> Iterator[tuple[str, str]]:
    """The address of each page, with the guards that say who may open it."""
    text = source.files[name]
    start = re.search(r"export const \w*ROUTES\w*(?:: *[^=\n]+)? *= *", text)
    found, _ = parse(text, start.end())
    yield from follow(source, name, found, before)


def follow(source: Source, name: str, found: list[Any], before: str) -> Iterator[tuple[str, str]]:
    for route in found:
        if isinstance(route, str) and "? {" in route:
            # Only on when the configuration says so
            route, _ = parse(route, route.index("? {") + 2)
        if not isinstance(route, dict) or "path" not in route:
            continue
        path = source.text_of(route["path"]).strip("/")
        address = f"{before}/{path}".rstrip("/")
        guards = route.get("canActivate") or []
        guards = sorted({guard for guard in guards if isinstance(guard, str)} - {"endUserAgreementCurrentUserGuard"})
        if "component" in route or "loadChildren" in route or guards:
            yield address or "/", " ".join(guards)
        yield from follow(source, name, route.get("children") or [], address)
        other = re.search(r"import\(\s*'([^']+)'", route.get("loadChildren", ""))
        if other:
            parts: list[str] = []
            for part in (PurePosixPath(name).parent / f"{other[1]}.ts").parts:
                parts = parts[:-1] if part == ".." else [*parts, part]
            file = "/".join(parts)
            # The same pages can be at two addresses, such as items and entities
            if file not in source.followed:
                source.followed.add(file)
                yield from routes(source, file, address)


def signs(source: Source) -> dict[str, str]:
    """What tells what the web interface can do, with what would change in each."""
    found: dict[str, set[str]] = {}

    def add(kind: str, name: str, about: str = "") -> None:
        found.setdefault(f"{kind} {name}", set()).add(about)

    for address, guards in routes(source):
        add("page", address, guards)
    for name, text in source.files.items():
        if name.endswith(".menu.ts"):
            for label in re.findall(r"text: *['`]([^'`]+)['`]", text):
                add("menu", re.sub(r"^menu\.section\.", "", label))
            add("menu", PurePosixPath(name).name)
        elif name.endswith("feature-id.ts"):
            for feature in re.findall(r"= *'(\w+)'", text):
                add("permission", feature)
        elif name.endswith("sections-type.ts"):
            for step in re.findall(r"= *'([\w-]+)'", text):
                add("step", step)
        elif name.endswith("item-status.component.ts"):
            for operation in re.findall(r"new ItemOperation\('([\w-]+)'", text):
                add("operation", operation)
    for place in PLACES:
        for name in source.names:
            rest = name.removeprefix(f"{place}/")
            if rest != name and "/" in rest:
                add("folder", f"{place}/{rest.split('/')[0]}".removeprefix(f"{APP}/"))
    return {name: " | ".join(sorted(about - {""})) for name, about in sorted(found.items())}


def functions_with(functions: list[dict[str, Any]], sign: str) -> list[str]:
    """The names of the functions that a sign is about."""
    return [one["name"] for one in functions if any(fnmatchcase(sign, pattern) for pattern in one["signs"])]


def check(functions: list[dict[str, Any]], found: dict[str, str]) -> list[str]:
    """What is wrong in the file, against the commit that it says."""
    missing = [f"No function has {sign}" for sign in found if not functions_with(functions, sign)]
    unused = [
        f"There is no {pattern}, of {one['name']}"
        for one in functions
        for pattern in one["signs"]
        if not any(fnmatchcase(sign, pattern) for sign in found)
    ]
    return missing + unused


def table(title: str, rows: list[tuple[str, str]]) -> list[str]:
    if not rows:
        return []
    return [f"## {title}", "", "| What | Part of |", "| --- | --- |", *(f"| {one} | {two} |" for one, two in rows), ""]


def describe_changes(clone: str, known: dict[str, Any]) -> str:
    branch, commit = newest_release_branch(clone)
    old, new = signs(Source(clone, known["commit"])), signs(Source(clone, commit))
    functions = known["function"]

    def about(names: list[str]) -> list[tuple[str, str]]:
        return [(f"`{name}`", "; ".join(functions_with(functions, name)) or "Nothing yet") for name in names]

    lines = [
        *table("New", about([name for name in new if name not in old])),
        *table("Gone", about([name for name in old if name not in new])),
        *table(
            "Changed who may use it",
            [
                (f"`{name}`: `{old[name] or 'everyone'}` is now `{new[name] or 'everyone'}`", part)
                for name in new
                if name in old and old[name] != new[name]
                for part in ["; ".join(functions_with(functions, name))]
            ],
        ),
    ]
    if branch != known["branch"]:
        lines = [f"There is a new version: `{branch}` (this app was compared with `{known['branch']}`).", "", *lines]
    if not lines:
        return ""
    return "\n".join(
        [
            f"[Everything that changed]({URL}/compare/{known['commit']}...{commit})",
            "",
            *lines,
            "The skill `update-angular` says what to do. After that, put these lines in `.github/dspace-angular.toml`:",
            "```",
            f'branch = "{branch}"',
            f'commit = "{commit}"',
            "```",
        ]
    )


def page(known: dict[str, Any]) -> str:
    """What the web interface can do, for the documentation."""
    functions = known["function"]
    done = [one for one in functions if "where" in one]
    planned = sorted((one for one in functions if "version" in one), key=lambda one: one["version"])
    left_out = [one for one in functions if "reason" in one]
    lines = [
        "# Compared with the web interface",
        "",
        "Everything that the web interface of DSpace can do has a place in this app, or a reason not to have one. Each",
        "week a check looks for what is new there. This is the comparison with",
        f"[dspace-angular {known['branch'].removeprefix('dspace-').replace('_', '.')}]({URL}/tree/{known['commit']}).",
        "",
        "What you see also depends on your repository, and on what your account may do.",
        "",
        "## What is here",
        "| In the web interface | Here |",
        "| --- | --- |",
        *(f"| {one['name']} | {one['where']} |" for one in done),
        "",
    ]
    if planned:
        lines += ["## What is still to come", "| In the web interface | Version |", "| --- | --- |"]
        lines += [*(f"| {one['name']} | {one['version']} |" for one in planned), ""]
    lines += ["## What stays out", "| In the web interface | Why |", "| --- | --- |"]
    return "\n".join([*lines, *(f"| {one['name']} | {one['reason']} |" for one in left_out), ""])


def main():
    known = tomllib.loads(FILE.read_text(encoding="utf-8"))
    if sys.argv[1] == "--page":
        print(page(known), end="")
    elif sys.argv[2:] == ["--check"]:
        if problems := check(known["function"], signs(Source(sys.argv[1], known["commit"]))):
            sys.exit("\n".join(problems))
    elif text := describe_changes(sys.argv[1], known):
        print(text)


if __name__ == "__main__":
    main()
