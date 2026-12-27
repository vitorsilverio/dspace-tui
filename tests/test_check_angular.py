import re
import subprocess
import tomllib
from pathlib import Path

import check_angular
import pytest

ROOT = Path(__file__).parent.parent
APP = """
import { ADMIN_PATH } from './paths';
export const APP_ROUTES: Route[] = [
  { path: '', component: Home, pathMatch: 'full' }, // A comment, with a { bracket
  {
    path: ADMIN_PATH,
    loadChildren: () => import('./admin/admin-routes')
      .then((m) => m.ROUTES),
    canActivate: [siteAdministratorGuard, endUserAgreementCurrentUserGuard],
  },
  { path: 'also', loadChildren: () => import('./admin/admin-routes').then((m) => m.ROUTES) },
];
"""
ADMIN = """
const PEOPLE = 'people';
export const ROUTES: Route[] = [
  ...others,
  { path: `${PEOPLE}/:id`, component: Person, data: { title: 'a, [b' } },
  environment.has.it ? { path: 'privacy', component: Privacy } : undefined,
].filter((route: Route) => hasValue(route));
"""
MENU = "model: { type: MenuItemType.LINK, text: 'menu.section.people', link: '/admin/people' }"
FEATURES = "export enum FeatureID { CanMove = 'canMove', }"


@pytest.fixture
def clone(tmp_path):
    """A small web interface, with a commit in each of two versions."""

    def git(*args: str) -> str:
        identity = ("-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false")
        return subprocess.run(
            ["git", "-C", tmp_path, *identity, *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(version: int, files: dict[str, str]) -> str:
        for name, text in files.items():
            (tmp_path / "src/app" / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / "src/app" / name).write_text(text)
        git("add", ".")
        git("commit", "--quiet", "--message", "Changes")
        git("update-ref", f"refs/remotes/origin/dspace-{version}_x", "HEAD")
        return git("rev-parse", "HEAD")

    git("init", "--quiet")
    first = commit(
        9,
        {
            "app-routes.ts": APP,
            "admin-paths.ts": "export const ADMIN_PATH = 'admin';",
            "admin/admin-routes.ts": ADMIN,
            "shared/people.menu.ts": MENU,
            "feature-id.ts": FEATURES,
        },
    )
    return str(tmp_path), first, commit


def test_finds_what_there_is_to_do(clone):
    folder, first, _ = clone
    assert check_angular.signs(check_angular.Source(folder, first)) == {
        "folder admin": "",
        "folder shared": "",
        "menu people": "",
        "menu people.menu.ts": "",
        "page /": "",
        "page /admin": "siteAdministratorGuard",
        "page /admin/people/:id": "",
        "page /admin/privacy": "",
        "page /also": "",
        "permission canMove": "",
    }


def test_says_what_is_new(clone, monkeypatch, capsys, tmp_path):
    folder, first, commit = clone
    known = tmp_path / "known.toml"
    known.write_text(
        f'branch = "dspace-9_x"\ncommit = "{first}"\n[[function]]\nname = "People"\nwhere = "Administration"\n'
        'signs = ["page /*", "folder *", "menu *", "permission canMove"]\n'
    )
    monkeypatch.setattr(check_angular, "FILE", known)
    monkeypatch.setattr("sys.argv", ["check_angular.py", folder])
    check_angular.main()
    assert capsys.readouterr().out == ""

    second = commit(
        10,
        {
            "app-routes.ts": APP.replace("siteAdministratorGuard, ", ""),
            "admin/admin-routes.ts": ADMIN.replace("'privacy'", "'terms'"),
            "feature-id.ts": FEATURES.replace(", }", ", CanFly = 'canFly' }"),
        },
    )
    check_angular.main()
    said = capsys.readouterr().out
    assert "There is a new version: `dspace-10_x` (this app was compared with `dspace-9_x`)." in said
    assert "| `page /admin/terms` | People |" in said and "| `permission canFly` | Nothing yet |" in said
    assert "| `page /admin/privacy` | People |" in said.partition("## Gone")[2]
    assert "| `page /admin`: `siteAdministratorGuard` is now `everyone` | People |" in said
    assert said.endswith(f'```\nbranch = "dspace-10_x"\ncommit = "{second}"\n```\n')

    known.write_text(known.read_text().replace(first, second).replace('"menu *"', '"menu *", "step *"'))
    monkeypatch.setattr("sys.argv", ["check_angular.py", folder, "--check"])
    with pytest.raises(SystemExit) as problem:
        check_angular.main()
    assert str(problem.value) == "No function has permission canFly\nThere is no step *, of People"


KNOWN = tomllib.loads(check_angular.FILE.read_text(encoding="utf-8"))


def test_each_function_has_one_state():
    for function in KNOWN["function"]:
        assert len({"where", "version", "reason"} & function.keys()) == 1, function["name"]
        assert function["signs"], function["name"]


def test_nothing_is_late():
    """A version doesn't go out with something that was planned for it."""
    current = re.search(r'^version = "(.+)"$', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)[1]

    def number(version: str) -> tuple[int, ...]:
        return tuple(int(part) for part in version.split("."))

    late = [one["name"] for one in KNOWN["function"] if "version" in one and number(one["version"]) <= number(current)]
    assert late == []


def test_the_page_of_the_documentation_is_up_to_date():
    assert (ROOT / "docs" / "compared.md").read_text(encoding="utf-8") == check_angular.page(KNOWN)
