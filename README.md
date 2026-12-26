# dspace-tui
[![CI](https://github.com/vitorsilverio/dspace-tui/actions/workflows/ci.yml/badge.svg)](https://github.com/vitorsilverio/dspace-tui/actions/workflows/ci.yml)

Explore and manage any [DSpace](https://dspace.org) repository from the terminal. It works with DSpace 7 or later, through
its REST API, with nothing to install on the server.

It is made with [Textual](https://textual.textualize.io) and
[dspace-client](https://github.com/vitorsilverio/dspace-client).

**This is the beginning of the project:** for now it only connects to a server and says which one it is. The table below
shows what comes next.

## Versions
| Version | What it brings |
| --- | --- |
| 0.1.0 | The public part, without a login: home page with the recent submissions, search, communities and collections, items and their files |
| 0.2.0 | Login with a password, LDAP or a browser window, and a menu that only shows what the user may do |
| 0.3.0 | Submissions and review |
| 0.4.0 | Content administration: communities, collections, items, files and their permissions |
| 0.5.0 | Users, groups, metadata fields and file formats |
| 0.6.0 | System administration: processes, import and export, curation, reports, statistics, audit, health and alerts |
| 0.7.0 | Integrations: quality assurance, suggestions, COAR Notify, ORCID and OAI |
| 1.0.0 | Everything that an administrator does in the web interface that makes sense in a terminal |

The [milestones](https://github.com/vitorsilverio/dspace-tui/milestones) show what is done.

## Running it
It needs Python 3.11 or later and [Poetry](https://python-poetry.org).
```
git clone https://github.com/vitorsilverio/dspace-tui
cd dspace-tui
poetry install
poetry run dspace-tui https://demo.dspace.org/server
```
The address is the one of the REST API, which usually ends with `/server`.

## Passwords
The app never writes a password or a login token to the disk.

## Development
[AGENTS.md](https://github.com/vitorsilverio/dspace-tui/blob/main/AGENTS.md) has the rules of the project, for people and
for coding agents.
```
poetry run pytest            # offline, against a small simulated server
poetry run pytest -m demo    # read-only, on demo.dspace.org
poetry run pytest -m server  # on a local DSpace, see below
poetry run ruff check .
poetry run ruff format .
poetry run python scripts/check_licenses.py
```

The `server` tests need Docker. This starts an empty DSpace at http://localhost:8080/server, which takes a minute or two to
answer, and removes it at the end:
```
docker compose -f tests/docker/docker-compose.yml up --detach
docker compose -f tests/docker/docker-compose.yml down --volumes
```
Set `DSPACE_VERSION=dspace-9_x` before the first command to use another version. The administrator is `admin@example.org`,
with the password `admin`.

## Publishing a version
Publish a [release](https://github.com/vitorsilverio/dspace-tui/releases/new) with a tag like `v0.1.0`, after the merge of
the pull request that sets that version in `pyproject.toml`. The workflow runs every check and sends the package to PyPI.
It stops before that if the tag and the version differ.

PyPI has to trust the workflow, which is set up once in the
[publishing settings](https://pypi.org/manage/account/publishing/) of the maintainer's account: project `dspace-tui`, owner
`vitorsilverio`, repository `dspace-tui`, workflow `python-publish.yml` and environment `pypi`.

## License
[MIT](https://github.com/vitorsilverio/dspace-tui/blob/main/LICENSE)
