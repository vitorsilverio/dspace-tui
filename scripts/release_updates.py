"""Merge an update of Dependabot, and make a release when it changed what the package asks pip to install.

`main` is protected, so the new version number goes into the pull request of the update, and the checks run again there:

    update PULL COMMIT   Merge the pull request, or make the commit that sets its number, for the workflow to push
    release              Release main when it asks for something else than the last release

Both compare with the last release, so they can run at any time. When there is nothing to do, they only say why.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

PACKAGE = "src"
DEPENDABOT = "dependabot[bot]"
WORKFLOW = "github-actions[bot]"
AUTHOR = ("-c", f"user.name={WORKFLOW}", "-c", f"user.email={WORKFLOW}@users.noreply.github.com")
# With this in the message of a commit, Dependabot goes on updating its pull request, and drops the commit when it does
SKIP = "[dependabot skip]"


def run(*command: str) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def requirements(pyproject: str) -> dict[str, str]:
    """What pip reads from the package: the version of each dependency, with the ones of the extras."""
    project = tomllib.loads(pyproject)["project"]
    found = {"python": project["requires-python"]}
    for dependencies in (project["dependencies"], *project["optional-dependencies"].values()):
        for dependency in dependencies:
            name, versions = re.fullmatch(r"([\w.-]+(?:\[.*?\])?)\s*(.*)", dependency).groups()
            found[name] = versions
    return found


def version_of(pyproject: str) -> str:
    return tomllib.loads(pyproject)["project"]["version"]


def number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version)[:3])


def next_version(version: str) -> str:
    major, minor, patch = number(version)
    return f"{major}.{minor}.{patch + 1}"


def last_release() -> str:
    versions = [tag[1:] for tag in run("git", "tag").split() if re.fullmatch(r"v\d+\.\d+\.\d+", tag)]
    return max(versions, key=number)


def planned_version(last: str) -> tuple[str, int] | None:
    """A version after the last one in an open pull request of this repository. Those of forks could have anything."""
    pulls = json.loads(run("gh", "pr", "list", "--limit", "100", "--json", "number,isCrossRepository,headRefName"))
    for pull in pulls:
        if not pull["isCrossRepository"] and not pull["headRefName"].startswith("dependabot/"):
            run("git", "fetch", "--quiet", "origin", f"refs/pull/{pull['number']}/head")
            version = version_of(run("git", "show", "FETCH_HEAD:pyproject.toml"))
            if number(version) > number(last):
                return version, pull["number"]
    return None


def came_with_an_update(version: str) -> bool:
    """Whether this version is in main because of an update, and not of a pull request of the maintainer."""
    change = f'version = "{version}"'
    return run("git", "log", "-1", "--format=%an", "-S", change, "--", "pyproject.toml").strip() == WORKFLOW


def reason_to_wait(last: str, current: str) -> str | None:
    """Why there is no release of main with this pyproject.toml, or None when there is one."""
    if requirements(run("git", "show", f"v{last}:pyproject.toml")) == requirements(current):
        return f"The package asks for the same as {last}, so nothing changes for who installs it."
    waiting = number(version_of(current)) > number(last)
    if waiting and not came_with_an_update(version_of(current)):
        return f"Version {version_of(current)} is in main and was not released yet. This goes out with it."
    if run("git", "diff", "--name-only", f"v{last}", "HEAD", "--", PACKAGE):
        return f"The code in main changed after {last}. This goes out with the next version."
    if not waiting and (planned := planned_version(last)):
        return f"The pull request #{planned[1]} has version {planned[0]}. This goes out with it."
    return None


def notes(released: str, current: str) -> str:
    before, after = requirements(released), requirements(current)
    lines = ["This version only changes which versions of other packages it works with:", ""]
    for name in sorted(before | after):
        if name not in after:
            lines.append(f"- `{name}` is not needed any more.")
        elif name not in before:
            lines.append(f"- `{name}`: `{after[name]}`. It is new.")
        elif before[name] != after[name]:
            lines.append(f"- `{name}`: `{after[name]}`. Before, it was `{before[name]}`.")
    return "\n".join(lines)


def set_version(folder: Path, version: str) -> None:
    pyproject = folder / "pyproject.toml"
    content, changes = re.subn(
        r'^version = ".*"$',
        f'version = "{version}"',
        pyproject.read_text(encoding="utf-8"),
        count=1,
        flags=re.MULTILINE,
    )
    assert changes and version_of(content) == version
    pyproject.write_text(content, encoding="utf-8")
    message = f"Version {version} {SKIP}"
    run("git", "-C", str(folder), *AUTHOR, "commit", "--quiet", "--message", message, "pyproject.toml")


def output(**values: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        for name, value in values.items():
            print(f"{name}={value}", file=file)


def merge(pull: str, commit: str) -> None:
    # It refuses when the pull request has something newer than what the checks saw
    run("gh", "pr", "merge", pull, "--merge", "--match-head-commit", commit)


def update(pull: str, commit: str) -> None:
    found = json.loads(run("gh", "api", f"repos/{{owner}}/{{repo}}/pulls/{pull}"))
    branch = found["head"]["ref"]
    if found["state"] != "open" or found["head"]["sha"] != commit:
        print(f"::notice::The pull request #{pull} was closed or changed after these checks.")
        return
    run("git", "fetch", "--quiet", "origin", f"refs/pull/{pull}/head")
    commits = [line.split(" ", 1) for line in run("git", "log", "--format=%H %an", f"HEAD..{commit}").splitlines()]
    if (
        found["user"]["login"] != DEPENDABOT
        or not branch.startswith("dependabot/")
        or {author for _, author in commits} - {DEPENDABOT, WORKFLOW}
    ):
        print(f"::notice::The pull request #{pull} is not only of Dependabot, so the maintainer merges it.")
        return

    main_commit = run("git", "rev-parse", "HEAD").strip()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary) / "update"
        # What Dependabot did, on top of main as it is now, without a number that an earlier run gave
        start = next(sha for sha, author in commits if author == DEPENDABOT)
        run("git", "worktree", "add", "--quiet", "--detach", str(folder), start)
        try:
            run("git", "-C", str(folder), *AUTHOR, "merge", "--quiet", "-m", f"Merge main {SKIP}", main_commit)
            current = (folder / "pyproject.toml").read_text(encoding="utf-8")
            last = last_release()
            version = next_version(last)
            if reason := reason_to_wait(last, current):
                print(f"::notice::{reason}")
            elif number(version_of(current)) > number(last):
                print(f"::notice::Version {version_of(current)} is in main and takes this along.")
            elif version_of(run("git", "show", f"{commit}:pyproject.toml")) == version:
                print(f"::notice::The checks passed with version {version}.")
            elif os.environ.get("HAS_KEY") != "true":
                print(f"::warning::Without the secret DEPENDABOT_BRANCH_KEY, only the tag gets version {version}.")
            else:
                set_version(folder, version)
                output(branch=branch, commit=run("git", "-C", str(folder), "rev-parse", "HEAD").strip(), before=commit)
                print(f"::notice::Version {version} goes into the pull request #{pull}, and the checks run again.")
                return
        finally:
            run("git", "worktree", "remove", "--force", str(folder))
    merge(pull, commit)


def release() -> None:
    last = last_release()
    released = run("git", "show", f"v{last}:pyproject.toml")
    current = run("git", "show", "HEAD:pyproject.toml")
    if reason := reason_to_wait(last, current):
        print(f"::notice::No release. {reason}")
        return
    version = version_of(current)
    if number(version) <= number(last):
        version = next_version(last)
        set_version(Path.cwd(), version)
    tag = f"v{version}"
    run("git", "tag", tag)
    run("git", "push", "--quiet", "origin", f"refs/tags/{tag}")
    try:
        run("gh", "release", "create", tag, "--verify-tag", "--title", version, "--notes", notes(released, current))
    except subprocess.CalledProcessError:
        # Without its release, the tag would make the next run think that this version is out
        run("git", "push", "--quiet", "--delete", "origin", f"refs/tags/{tag}")
        raise
    output(tag=tag)
    print(f"::notice::Released {version}.")


if __name__ == "__main__":
    {"update": update, "release": release}[sys.argv[1]](*sys.argv[2:])
