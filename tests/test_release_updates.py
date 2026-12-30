"""The merge and the release of an update of Dependabot, on real git repositories, with a simulated gh."""

import json
import re
import subprocess
import tomllib

import pytest
import release_updates

PYPROJECT = """
[project]
name = "dspace-tui"
version = "1.0.1"
requires-python = ">=3.11,<4.0"
dependencies = [
    "dspace-client >=1.0.1,<2.0.0",
    "httpx >=0.24.1,<1.0",
]

[project.optional-dependencies]
browser = ["dspace-client[browser] >=1.0.1,<2.0.0"]
images = ["textual-image >=0.14,<0.15; python_version >= '3.12'"]

[tool.poetry.group.dev.dependencies]
ruff = "==0.17.8"
"""

MAINTAINER = ("-c", "user.name=Maintainer", "-c", "user.email=maintainer@example.org")


class Repository:
    def __init__(self, folder):
        self.folder = folder
        self.pulls = []
        self.releases = {}
        self.refuses = False
        self.heads = {}
        self.merged = []
        self.login = release_updates.DEPENDABOT
        self.output = folder / "output"
        self.git("init", "--quiet", "--bare", "--initial-branch=main", str(folder / "origin"))
        self.git("clone", "--quiet", str(folder / "origin"), str(folder / "work"))
        self.git("checkout", "--quiet", "-B", "main")
        self.write("pyproject.toml", PYPROJECT)
        (folder / "work" / release_updates.PACKAGE).mkdir(parents=True)
        self.write(f"{release_updates.PACKAGE}/code.py", "")
        self.commit()
        for tag in ("v0.9.0", "v1.0.1", "v1.0.0", "docs"):
            self.git("tag", tag)
        self.git("push", "--quiet", "--tags", "origin", "main")

    def git(self, *command):
        work = self.folder / "work"
        where = ("-C", str(work)) if work.exists() else ()
        return subprocess.run(
            ("git", *where, *MAINTAINER, *command), check=True, capture_output=True, encoding="utf-8"
        ).stdout.strip()

    def write(self, name, content):
        (self.folder / "work" / name).write_text(content, encoding="utf-8")

    def replace(self, old, new):
        text = (self.folder / "work" / "pyproject.toml").read_text(encoding="utf-8")
        assert old in text
        self.write("pyproject.toml", text.replace(old, new))

    def commit(self):
        self.git("add", ".")
        self.git("commit", "--quiet", "--message", "Change")

    def pull(self, version, fork=False):
        """Open a pull request that sets the version, and go back to main."""
        self.git("checkout", "--quiet", "-b", "planned")
        self.replace('version = "1.0.1"', f'version = "{version}"')
        self.commit()
        self.git("push", "--quiet", "origin", "planned:refs/pull/50/head")
        self.git("checkout", "--quiet", "main")
        self.pulls = [{"number": 50, "isCrossRepository": fork, "headRefName": "planned"}]

    def update(self, old, new, author=release_updates.DEPENDABOT, number=60):
        """Open a pull request that makes this change, as Dependabot does, and go back to main."""
        self.git("checkout", "--quiet", "-B", f"update-{number}", "main")
        self.replace(old, new)
        self.git("commit", "--quiet", "--all", "--message", "Bump", "--author", f"{author} <someone@example.org>")
        self.git("push", "--quiet", "origin", f"HEAD:refs/pull/{number}/head")
        self.heads[number] = self.git("rev-parse", "HEAD")
        self.git("checkout", "--quiet", "main")

    def checked(self, number=60):
        """Run what comes after the checks of a pull request. Returns the version that it pushed there, if any."""
        self.output.unlink(missing_ok=True)
        release_updates.update(str(number), self.heads[number])
        if not self.output.exists():
            self.git("pull", "--quiet", "--ff-only", "origin", "main")
            release_updates.release()
            return None
        values = dict(line.split("=", 1) for line in self.output.read_text().splitlines())
        assert values["branch"] == f"dependabot/pip/update-{number}"
        assert values["before"] == self.heads[number]
        self.git("push", "--quiet", "--force", "origin", f"{values['commit']}:refs/pull/{number}/head")
        self.heads[number] = values["commit"]
        return release_updates.version_of(self.git("show", f"{values['commit']}:pyproject.toml"))

    def merge(self, number, commit):
        assert commit == self.heads[number]
        self.git("fetch", "--quiet", "origin", "main")
        self.git("checkout", "--quiet", "--detach", "FETCH_HEAD")
        self.git("merge", "--quiet", "--no-ff", "--message", f"Merge pull request #{number}", commit)
        self.git("push", "--quiet", "origin", "HEAD:main")
        self.git("checkout", "--quiet", "main")
        self.merged.append(number)

    def main_version(self):
        return release_updates.version_of(self.git("show", "origin/main:pyproject.toml"))

    def gh(self, *command):
        if command[:2] == ("pr", "list"):
            return json.dumps(self.pulls)
        if command[0] == "api":
            number = int(command[1].rsplit("/", 1)[1])
            head = {"ref": f"dependabot/pip/update-{number}", "sha": self.heads[number]}
            state = "closed" if number in self.merged else "open"
            return json.dumps({"state": state, "head": head, "user": {"login": self.login}})
        if command[:2] == ("pr", "merge"):
            assert command[3:5] == ("--merge", "--match-head-commit")
            self.merge(int(command[2]), command[5])
            return ""
        assert command[:2] == ("release", "create")
        if self.refuses:
            raise subprocess.CalledProcessError(1, "gh")
        self.releases[command[2]] = command[command.index("--notes") + 1]
        return ""

    def tags(self):
        return self.git("ls-remote", "--tags", "origin")


@pytest.fixture
def repository(tmp_path, monkeypatch):
    repository = Repository(tmp_path)
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("HAS_KEY", "true")
    real = release_updates.run
    monkeypatch.setattr(release_updates, "run", lambda *c: repository.gh(*c[1:]) if c[0] == "gh" else real(*c))
    return repository


def test_releases_the_next_version(repository, tmp_path):
    repository.replace("<1.0", "<2.0")
    repository.commit()
    main = repository.git("rev-parse", "main")
    release_updates.release()
    assert repository.releases == {
        "v1.0.2": "This version only changes which versions of other packages it works with:\n\n"
        "- `httpx`: `>=0.24.1,<2.0`. Before, it was `>=0.24.1,<1.0`."
    }
    assert (tmp_path / "output").read_text() == "tag=v1.0.2\n"
    # Without the number in main, the tag has one commit more, and main on the server stays as it was
    assert "refs/tags/v1.0.2" in repository.tags()
    assert repository.git("rev-parse", "v1.0.2~1") == main
    assert repository.git("diff", "--unified=0", main, "v1.0.2").splitlines()[-2:] == [
        '-version = "1.0.1"',
        '+version = "1.0.2"',
    ]
    assert "1.0.1" in repository.git("show", "origin/main:pyproject.toml")


def test_the_optional_dependencies_count_too(repository):
    repository.replace("<0.15", "<0.16")
    repository.commit()
    release_updates.release()
    assert "`textual-image`: `>=0.14,<0.16; python_version >= '3.12'`" in repository.releases["v1.0.2"]


def test_a_second_update_gets_another_version(repository):
    repository.replace("<1.0", "<2.0")
    repository.commit()
    release_updates.release()
    repository.git("reset", "--quiet", "--hard", "HEAD~1")
    # Nothing new in main
    release_updates.release()
    assert list(repository.releases) == ["v1.0.2"]
    repository.replace("<0.15", "<0.16")
    repository.commit()
    release_updates.release()
    assert list(repository.releases) == ["v1.0.2", "v1.0.3"]
    assert "httpx" not in repository.releases["v1.0.3"]


def test_no_release_when_the_package_asks_for_the_same(repository, tmp_path, capsys):
    repository.replace("0.17.8", "0.18.0")
    repository.write("poetry.lock", "newer")
    repository.commit()
    release_updates.release()
    assert not repository.releases
    assert not (tmp_path / "output").exists()
    assert "nothing changes for who installs it" in capsys.readouterr().out


def test_waits_for_a_version_that_is_in_main(repository, capsys):
    repository.replace("<1.0", "<2.0")
    repository.replace('version = "1.0.1"', 'version = "1.1.0"')
    repository.commit()
    release_updates.release()
    assert not repository.releases
    assert "Version 1.1.0 is in main and was not released yet" in capsys.readouterr().out


def test_does_not_release_code_that_waits_for_a_version(repository, capsys):
    repository.replace("<1.0", "<2.0")
    repository.write(f"{release_updates.PACKAGE}/code.py", "half = True")
    repository.commit()
    release_updates.release()
    assert not repository.releases
    assert "The code in main changed after 1.0.1" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("version", "fork", "releases"),
    [("1.0.2", False, 0), ("1.1.0", False, 0), ("2.0.0rc1", False, 0), ("1.0.0", False, 1), ("1.1.0", True, 1)],
)
def test_goes_out_with_the_version_of_an_open_pull_request(repository, version, fork, releases):
    repository.pull(version, fork)
    repository.replace("<1.0", "<2.0")
    repository.commit()
    release_updates.release()
    assert len(repository.releases) == releases


def test_can_run_again_when_the_release_fails(repository):
    repository.replace("<1.0", "<2.0")
    repository.commit()
    repository.refuses = True
    with pytest.raises(subprocess.CalledProcessError):
        release_updates.release()
    assert "v1.0.2" not in repository.tags()


def test_says_what_was_added_and_removed():
    text = release_updates.notes(PYPROJECT, PYPROJECT.replace("httpx >=0.24.1,<1.0", "httpcore >=1.0"))
    assert "- `httpx` is not needed any more." in text
    assert "- `httpcore`: `>=1.0`. It is new." in text


def test_reads_the_project(monkeypatch):
    with open("pyproject.toml", encoding="utf-8") as file:
        text = file.read()
    assert {"dspace-client", "dspace-client[browser]", "httpx", "textual", "textual-image"} <= set(
        release_updates.requirements(text)
    )
    assert release_updates.number(release_updates.version_of(text)) >= (0, 5, 0)


def test_each_version_of_dspace_client_makes_a_release():
    with open("pyproject.toml", "rb") as file:
        project = tomllib.load(file)
    # The exact version, in one place. Dependabot changes only the first of two equal ones
    versions = [d for d in project["project"]["dependencies"] if d.startswith("dspace-client")]
    assert len(versions) == 1
    assert re.fullmatch(r"dspace-client ==\d+\.\d+\.\d+", versions[0])
    assert project["project"]["optional-dependencies"]["browser"] == ["dspace-client[browser]"]
    # With this table, Dependabot leaves the versions of [project] as they are
    assert "poetry" not in project["tool"]


def test_github_accepts_how_dependabot_changes_versions():
    with open(".github/dependabot.yml", encoding="utf-8") as file:
        strategies = re.findall(r"^ +versioning-strategy: (\S+)$", file.read(), re.MULTILINE)
    # With "widen", which exists for other languages, GitHub refuses the file and there are no updates
    assert strategies == ["increase-if-necessary"]


def test_the_number_goes_through_the_checks_of_the_update(repository):
    repository.update("<1.0", "<2.0")
    assert repository.checked() == "1.0.2"
    # Nothing is merged or released before the checks passed with the number
    assert not repository.merged
    assert not repository.releases
    assert repository.checked() is None
    assert repository.merged == [60]
    assert repository.main_version() == "1.0.2"
    assert list(repository.releases) == ["v1.0.2"]
    assert "`httpx`: `>=0.24.1,<2.0`" in repository.releases["v1.0.2"]
    assert repository.git("rev-parse", "v1.0.2") == repository.git("rev-parse", "origin/main")
    # Dependabot may still change its pull request
    assert repository.git("log", "-1", "--format=%s", repository.heads[60]) == "Version 1.0.2 [dependabot skip]"


def test_an_update_that_changes_nothing_for_who_installs_it_is_only_merged(repository):
    repository.update("0.17.8", "0.18.0")
    assert repository.checked() is None
    assert repository.merged == [60]
    assert repository.main_version() == "1.0.1"
    assert not repository.releases


def test_without_the_key_only_the_tag_has_the_number(repository, monkeypatch, capsys):
    monkeypatch.setenv("HAS_KEY", "false")
    repository.update("<1.0", "<2.0")
    assert repository.checked() is None
    assert repository.merged == [60]
    assert repository.main_version() == "1.0.1"
    assert list(repository.releases) == ["v1.0.2"]
    assert "::warning::Without the secret DEPENDABOT_BRANCH_KEY" in capsys.readouterr().out


def test_two_updates_at_the_same_time_get_different_numbers(repository):
    repository.update("<1.0", "<2.0", number=60)
    repository.update("<0.15", "<0.16", number=61)
    assert repository.checked(60) == "1.0.2"
    assert repository.checked(61) == "1.0.2"
    assert repository.checked(60) is None
    # The number was taken meanwhile, so the checks run once more with the next one
    assert repository.checked(61) == "1.0.3"
    assert repository.checked(61) is None
    assert repository.main_version() == "1.0.3"
    assert list(repository.releases) == ["v1.0.2", "v1.0.3"]
    assert "httpx" not in repository.releases["v1.0.3"]


def test_an_update_waits_for_a_planned_version(repository):
    repository.pull("1.1.0")
    repository.update("<1.0", "<2.0")
    assert repository.checked() is None
    assert repository.merged == [60]
    assert repository.main_version() == "1.0.1"
    assert not repository.releases


def test_tries_the_release_again_after_the_merge(repository):
    repository.update("<1.0", "<2.0")
    repository.checked()
    repository.refuses = True
    with pytest.raises(subprocess.CalledProcessError):
        repository.checked()
    repository.git("tag", "--delete", "v1.0.2")
    repository.refuses = False
    # The pull request is closed now
    assert repository.checked() is None
    assert repository.merged == [60]
    assert list(repository.releases) == ["v1.0.2"]


def test_leaves_the_commits_of_someone_else_to_the_maintainer(repository, capsys):
    repository.update("<1.0", "<2.0", author="Someone")
    assert repository.checked() is None
    assert not repository.merged
    assert not repository.releases
    assert "the maintainer merges it" in capsys.readouterr().out


def test_leaves_the_pull_requests_of_someone_else(repository):
    repository.login = "someone"
    repository.update("<1.0", "<2.0")
    assert repository.checked() is None
    assert not repository.merged


def test_does_not_merge_what_the_checks_did_not_see(repository):
    repository.update("<1.0", "<2.0")
    checked = repository.heads[60]
    repository.heads[60] = "0" * 40
    release_updates.update("60", checked)
    assert not repository.merged
    assert not repository.output.exists()
