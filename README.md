# dspace-tui
[![Version](https://img.shields.io/pypi/v/dspace-tui)](https://pypi.org/project/dspace-tui/)
[![CI](https://github.com/vitorsilverio/dspace-tui/actions/workflows/ci.yml/badge.svg)](https://github.com/vitorsilverio/dspace-tui/actions/workflows/ci.yml)

Explore and manage any [DSpace](https://dspace.org) repository from the terminal. It helps administrators to control their
DSpaces without the web interface running. It works with DSpace 7 or later, only through its REST API, with nothing to install
or change on the server.

It is made with [Textual](https://textual.textualize.io) and
[dspace-client](https://github.com/vitorsilverio/dspace-client).

![The home page, with the recent submissions](https://raw.githubusercontent.com/vitorsilverio/dspace-tui/main/docs/home.png)

```
pipx install dspace-tui
dspace-tui demo.dspace.org
```
To log in through another site, such as ORCID or the one of your university, install it with
`pipx install "dspace-tui[browser]"`. It uses the Chrome that is on your computer.

To see the thumbnails of the items, install it with `pipx install "dspace-tui[images]"`. Terminals such as kitty, WezTerm,
iTerm2, Konsole and Windows Terminal show the picture itself, and the others colored blocks. For both,
`pipx install "dspace-tui[browser,images]"`. This part needs Python 3.12 or later.

The [documentation](https://vitorsilverio.github.io/dspace-tui/) explains every screen.

It needs Python 3.11 or later. The address can be the one of the web interface or of the REST API. Without an address, the
app asks for one and shows the servers that you used before.

## What you can do
- **Home:** the recent submissions, how much there is in the repository, and its main authors, subjects and dates. Press
  enter on an author or subject to see their items.
- **Search:** any words, or a value in one field, narrowed by the filters that the repository has, and sorted as you like.
  Press `g` to go to a handle, a DOI or a uuid. Administrators export what they find, and change who opens the files of many
  items at once.
- **Browse:** press `b` for the authors, subjects, titles, dates and the other lists of the repository, from A to Z.
- **Bookmarks:** press `*` to keep an item, a collection or a search with its filters, and `B` to come back to it. Each server
  has its own, and a name that you can choose.
- **Communities:** the whole tree, with the recent submissions of each community and collection. Press `f` to search inside
  one.
- **Your account:** press `l` to log in with a password, LDAP, or in the browser through Shibboleth, OpenID Connect, ORCID or
  SAML. You then see what your groups may see, and what you may do in the site. Change your name and your password, and
  choose the communities and collections that send you an email when there is something new. Administrators can also use the
  whole app as someone else, to see what that person sees, when the server allows it.
- **My DSpace:** after the login, your submissions, whether they are not sent, in review or in the repository, and the
  reviews that you can do. Press `a` to start a submission, or `i` to start one from a file, such as BibTeX, or from
  another service, such as Crossref. The form has the fields that the collection asks for, with the people of the repository
  as authors and the Creative Commons licenses, and saves each one as you go.
- **Reviews:** take one, look at the item and its files, and approve it, send it back with a reason, edit it, rate it or
  choose the reviewer. It depends on what the step of the workflow lets you do.
- **Waiting submissions:** administrators see how long each one waits and who has it. They can give the reviews to someone
  else, send back or delete many at once, let a group follow a submission, and save the list for a spreadsheet.
- **Items:** what they are about, all their metadata, and their files, to download, or to ask for when they are closed.
- **Content administration:** press `e` on an item, a collection or a community to edit its metadata, files and permissions,
  to open an item in the form of a submission, to move, hide, withdraw or delete it, or to create something in it. You only
  see what the server lets you do.
- **Versions and relations:** start a new version of an item and say what is different in it, relate it to people and projects,
  and show it in other collections. Give a collection a logo, and what its new items start with.
- **Metadata check-up:** what is missing in the items, and the spaces, accents, dates and numbers that are wrong. See each
  value before and after, correct many at once, and undo it if you change your mind.
- **Repeated items:** find the ones with the same DOI, or with the same title, author and year. Choose the one that stays, bring
  to it what only the others have, and withdraw them. You can undo it.
- **People and groups:** press `5` for the users, the groups and who is in them, the metadata fields and schemas, and the file
  formats. In the tree, choose who administers, submits to and reviews each collection.
- **System:** in the same tab, run the scripts of the server and follow what they write, see the health of each part, show an
  alert to everyone, write the texts of the site and the agreement of its users, and read the audit log and the reports. Export
  and import metadata and items, and run curation tasks, from the menu of a collection or an item.
- **Other systems:** accept or reject what OpenAIRE and others say that is missing in the items, start submissions from
  publications that they found, exchange messages with review services through COAR Notify, copy items from another repository
  through OAI-PMH, and choose what goes from your researcher profile to ORCID.
- **Statistics:** press `t` for the visits and downloads of an item, a collection, a community or the whole repository.

![The search, with its filters and a preview](https://raw.githubusercontent.com/vitorsilverio/dspace-tui/main/docs/search.png)

![The visits and downloads of an item](https://raw.githubusercontent.com/vitorsilverio/dspace-tui/main/docs/statistics.png)

![The metadata of an item, to edit](https://raw.githubusercontent.com/vitorsilverio/dspace-tui/main/docs/metadata.png)

![A submission, with what is still missing](https://raw.githubusercontent.com/vitorsilverio/dspace-tui/main/docs/submission.png)

| Key | What it does |
| --- | --- |
| `1` `2` `3` `4` `5` | Home, search, communities, My DSpace and the administration |
| `/` | Type a search |
| `enter` | Open what is under the cursor |
| `*` `B` | Bookmark what is on the screen, and see your bookmarks |
| `n` `p` | Next and previous page |
| `tab` | Go to the next box |
| `escape` | Go back |
| `e` | Manage an item, a collection or a community |
| `t` | Statistics |
| `a` `i` | Start a submission, or import one, in My DSpace |
| `u` | Add a file to a submission |
| `ctrl+s` | Save what you write, or send the submission |
| `l` | Log in, or see your account and log out |
| `c` | Change the server |
| `ctrl+p` | Themes and everything else |
| `q` | Quit |

The footer shows the other keys of each screen, and the mouse works too.

## Versions
| Version | What it brings |
| --- | --- |
| 0.1.0 | The public part, without a login: home page with the recent submissions, search, communities and collections, items and their files |
| 0.2.0 | Login with a password, LDAP or a browser window, and a menu that only shows what the user may do |
| 0.3.0 | Submissions and review |
| 0.4.0 | Content administration: communities, collections, items, files and their permissions |
| 0.4.1 | Animations while things load, with several requests at the same time |
| 0.5.0 | Users, groups, roles, metadata fields and file formats |
| 0.6.0 | System administration: processes, import and export, curation, reports, statistics, audit, health and alerts |
| 0.7.0 | Integrations: quality assurance, suggestions, COAR Notify, ORCID and OAI |
| 0.8.0 | People, projects and other kinds of items: what is related to each one, and searches in one kind |
| 0.9.0 | What waits for a review: how long, for whom, and what to do about many of them at once |
| 0.10.0 | Metadata check-up: what is missing or wrong in the items, corrected many at once, with a way back |
| 0.11.0 | Repeated items: find them, compare them and make one of each group, without deleting anything |
| 0.12.0 | Content: versions, relations with other items, other collections, logos and item templates |
| 0.13.0 | Submissions that start from a file or from another service, with a Creative Commons license and links to people |
| 0.13.1 | Metadata in several languages: an edit no longer changes the value of another language in DSpace 10, and keeps who can see a restricted value |
| 0.14.0 | Acting as someone else, browsing from A to Z, connecting a profile with ORCID, and the submission fields that were missing |
| 0.15.0 | The rest of the administration: texts of the site, who sees each value, supervision of submissions, access to many items and exports of searches |
| 0.16.0 | What readers have: their own account, emails about what is new, and copies of closed files. Items open in the form of a submission |
| 1.0.0 | Bookmarks, and names for the servers. Everything that the web interface does that makes sense in a terminal, checked screen by screen without it |

[This page](https://vitorsilverio.github.io/dspace-tui/compared/) compares the app with the web interface, part by part.

The [milestones](https://github.com/vitorsilverio/dspace-tui/milestones) show what is done.

From 1.0.0 to 2.0.0, the keys above keep doing the same, and the servers, bookmarks, theme and undo files that a version keeps
still work in the next ones. A new version of DSpace can bring new screens and new keys.

## What it keeps
The servers that you used, your bookmarks and the theme, in a
[small file](https://vitorsilverio.github.io/dspace-tui/explore/#bookmarks) in your settings folder, which you can copy to
another computer. The app never writes a password or a login token to the disk, so you log in again each time that you open it.

When you correct the metadata of many items or join repeated ones, what they had goes to a file in the data folder of your user,
so that you can undo it later. The items that you said that are not the same are in another file there.

Logging out has two options, because DSpace ends all the sessions of a user at once: only here, or everywhere.

## Development
[AGENTS.md](https://github.com/vitorsilverio/dspace-tui/blob/main/AGENTS.md) has the rules of the project, for people and
for coding agents. It needs [Poetry](https://python-poetry.org).
```
git clone https://github.com/vitorsilverio/dspace-tui
cd dspace-tui
poetry install
poetry run dspace-tui
poetry run pytest -n auto    # offline, against a small simulated server
poetry run pytest -m demo    # read-only, on demo.dspace.org
poetry run pytest -m server  # on a local DSpace, see below
poetry run ruff check .
poetry run ruff format .
poetry run python scripts/check_licenses.py
```

The documentation site is made from the files in `docs`:
```
poetry install
poetry run zensical serve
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

An update of Dependabot that changes which versions of other packages the app accepts makes its own release. `AGENTS.md` says
how.

PyPI has to trust the workflow, which is set up once in the
[publishing settings](https://pypi.org/manage/account/publishing/) of the maintainer's account: project `dspace-tui`, owner
`vitorsilverio`, repository `dspace-tui`, workflow `python-publish.yml` and environment `pypi`.

## License
[MIT](https://github.com/vitorsilverio/dspace-tui/blob/main/LICENSE)
