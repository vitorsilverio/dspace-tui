# Working on dspace-tui

A terminal app to explore and manage any DSpace repository, version 7 or later. It should be as pleasant to look at and as
quick to use as bpytop. Follow these rules whether you are a person or a coding agent.

## Rule number one
**Never touch the contracts of the backend. This interface only makes the APIs easier to use.** What the REST API of DSpace
doesn't let someone do, the app doesn't do: no SQL, no files on the server, no changes in its configuration, no rules for the
web server in front of it. When the API has no way, say so to the user, and offer the best that it allows.

It is for administrators to control their DSpaces **without dspace-angular running**. Whatever sends them to the web interface
is something that is still missing here. Logging in at the site of a provider, such as OpenID Connect or ORCID, is the exception.

## Rule number two
**Everything that dspace-angular can do has a place here.** `.github/dspace-angular.toml` has the whole list: what is here and
where, what is still to come and in which version, and what stays out and why. Only what needs a link of an email, or makes no
sense in a terminal, stays out, and the maintainer decides that. Each week a workflow looks for what is new in dspace-angular
and opens an issue. When you add or finish something, change the list and write `docs/compared.md` again. The skill
`update-angular` says how. Rule number one comes first: only through the API.

## What it is, and what it is not
- **For any DSpace.** Nothing may depend on how one repository is set up. Ask the server what it has, such as its search
  filters, login methods and entity types, and leave out what it doesn't have.
- **Built on [dspace-client](https://github.com/vitorsilverio/dspace-client).** The app never calls the REST API by itself.
  When the library lacks something or has a defect, open an issue or a pull request there, and wait for its next version.
- **Inspired by [dspace-angular](https://github.com/DSpace/dspace-angular),** the web interface. Look there for what each
  part has to do and for the names that DSpace users know. Don't copy its code: it has another license.
- **In English only.** There are no translations.

## The interface
- **Only show what the user may do.** The server decides that. `app.session.may` has the permissions for the whole site; for
  one object ask `client.is_authorized`. Use the same features that dspace-angular uses. A server can still refuse, so say why when it does.
- **The keyboard does everything,** and the footer shows the keys of the screen. The mouse works too. The same key does the
  same thing on every screen.
- **Never block.** The client is the one for asyncio, and every call to the server goes through `fill`, `app.ask` or
  `app.change`, in a worker. The first two stop when the person leaves. `app.change` is for what changes something, and goes
  on to its end. Ask for things that don't depend on each other at the same time, with `together` or `asyncio.gather`.
- **Show that something is going on.** `fill` does it: the shape of a list the first time, and after that a light on the
  border, while what was there stays. The other things that move are in `motion.py`. They are short, they never hold the
  person up, and they stop when nothing is loading. With `TEXTUAL_ANIMATIONS=none` nothing moves, and the app has to say the
  same without it.
- **Every error is a sentence for a person,** which says what happened and what to do. Nothing the server answers may close
  the app.
- **Ask before what can't be undone,** and say what is lost.
- **Use the colors of the theme,** such as `$primary`, and never color alone to say something. Check it at 80 columns and at
  a wide window, in a dark and in a light theme.

## Security
- Never write a password or a login token to the disk, to a log or to an error message.
- Text from a server is not trusted: it goes through `clean`, and into `Content` instead of a string with styles. Otherwise a
  title in a repository could send commands to the terminal or change the styles.
- Send the login only to the server that the person chose.

## Every change is tested
| Tests | Command | What they are for |
| --- | --- | --- |
| Unit | `poetry run pytest -n auto` | What the screens show and do, against the simulated server in `tests/conftest.py`. No network |
| Demo | `poetry run pytest -m demo` | That it opens real content on [demo.dspace.org](https://demo.dspace.org) |
| Server | `poetry run pytest -m server` | Everything on a disposable DSpace in Docker. The README says how to start it |

- `tests/depositing.py` is the part of the simulated server for submissions and reviews, `tests/managing.py` the one for the
  administration of the content, `tests/administering.py` the one for people, groups and registries, `tests/running.py` the one
  for scripts, statistics and the state of the server, `tests/integrating.py` the one for the other systems, and
  `tests/linking.py` the one for versions, relationships, item templates and logos. The disposable DSpace has its own simulated
  systems, in `tests/docker/services.py`.
- `tests/test_every_screen.py` opens every screen of the disposable DSpace by pressing its keys, as an administrator, as someone
  else and as an administrator who acts as them. It fails when one shows an error or doesn't go back. A new key that changes
  something without asking first goes in its `LEFT_ALONE`. The web interface isn't there, so what needs it fails too.
- The keys in the table of the README and what the app keeps on the disk stay as they are until 2.0.0.
- Test through the interface, with the keys that a person presses. See `run_test` in Textual. The tests turn off what moves,
  and `terminal(..., moving=True)` turns it on.
- The simulated server only knows what we told it. Copy its answers from a real one, and don't call something done until it
  ran on a real one.
- A bug fix starts with a test that fails because of the bug.
- The demo site is shared by everyone. Only read from it, and never log out there, because that ends the sessions of
  everyone who uses the same account. Its content changes, so don't expect a specific item.
- Never skip or loosen a test to make the checks pass.

## Code
- `src/dspace_tui/cli.py`: the command and its arguments.
- `src/dspace_tui/app.py`: the server that is open, and going from a screen to another. Each tab is a Textual mode, with its
  own stack of screens.
- `src/dspace_tui/connection.py`: connecting to a server, and asking it for several things at the same time. It turns what can
  go wrong into sentences. Its `Client` asks for the values in every language, because DSpace 10 hides the ones that are not
  in the language of the reader, and refuses a change by place when values can be hidden. It also sends back the level of
  security that a value has, because a change without it takes the restriction out. A value that goes to another item needs
  its own, as in `add_again`. Every request goes through it: never make another client.
- `src/dspace_tui/motion.py`: what moves while something loads or arrives.
- `src/dspace_tui/objects.py`: what to show of the objects of a server, and `clean`.
- `src/dspace_tui/session.py` and `account.py`: who is logged in and what they may do, and the screens to log in and out. A
  login is a new client, and `session_changed` tells every screen to load again. When an administrator acts as someone else,
  `answer` in `app.py` asks everything in the name of that person, and `myself` keeps who is really there.
- `src/dspace_tui/settings.py`: what is kept on the disk. People copy this file and change it by hand, so it is read with care, and
  what an old version wrote has to work in the next ones. Every change starts from what is in the file, through `change`.
- `src/dspace_tui/bookmarks.py`: the kinds of bookmarks, and how to open each one. `bookmark` of a `ServerScreen` says what leads
  back to it. A new screen with a search needs one.
- `src/dspace_tui/widgets.py`: what the screens share. `ServerScreen` is the base of the screens that show a server, and its
  `fill` asks the server for the content of a widget, with the loading sign and the error.
- `src/dspace_tui/dialogs.py`: the windows on top of a screen. `Editor` stays open until the server accepted what was
  written, so that a refusal or a login that ran out loses nothing. `Question` comes before what can't be undone.
- `src/dspace_tui/mine.py`, `submission.py`, `fields.py` and `review.py`: the submissions and reviews of who is logged in, the
  form, the ways to fill in each kind of field, and the decision of the reviewer. `sources.py` starts a submission from a file
  or from another service, `commons.py` chooses its Creative Commons license, and `linked.py` has the values that are other
  items: DSpace keeps them as relationships, and only the text is in the field. `grouped.py` has the fields with others inside:
  the first value of each one is the first entry, and `NOTHING` fills in the places of what an entry doesn't have.
  `special.py` has the steps that only some repositories turn on. An item in the repository opens in the same form, as an
  `edititem` of DSpace 10, and it can have more values than the form expects, which have to stay.
- `src/dspace_tui/manage.py`, `metadata.py`, `files.py` and `policies.py`: changing the content. `allowed` asks the server
  what the user may do with an object, and the menus only have that. Before a value is replaced or removed, it is read again,
  so that nobody overwrites what someone else wrote meanwhile. `restricted.py` has who sees each value, here and in the
  form of a submission. The models of dspace-client have no such level, so it is read and sent apart.
- `src/dspace_tui/versions.py`, `relating.py`, `mapping.py`, `template.py` and `logo.py`: the versions of an item, what it is
  related to, the other collections where it appears, what new items start with, and the logos. The server only answers whether
  a version may change through its item, because dspace-client has no way to ask it about a version.
- `src/dspace_tui/admin.py`: the tab of the administration. Each list is a `Section`, which finds, creates and deletes its
  things. `people.py` has the screens of a person and of a group, and `roles.py` the groups with a role in a collection.
- `src/dspace_tui/sections.py` and `system.py`: what a `Section` is, and the ones about the server: processes, health, alert,
  audit and reports. An `optional` one only shows up when the server has it. `texts.py` has what the pages of the web
  interface say.
- `src/dspace_tui/processes.py` and `batch.py`: running a script and following its process, and what scripts do with an item, a
  collection or a community.
- `src/dspace_tui/statistics.py`: the visits and downloads.
- `src/dspace_tui/quality.py`, `suggestions.py`, `notify.py` and `harvest.py`: what other systems say about the items, the
  publications that they found, the messages of COAR Notify, and the collections that copy from another repository.
- `src/dspace_tui/profile.py`: the researcher profile of who is logged in, and what goes from it to ORCID. `orcid.py`
  asks ORCID for the permission in a browser window, because the page that it goes back to is one of the web interface.
- `src/dspace_tui/me.py`, `about.py` and `copies.py`: what readers have: their own account with the emails about what is new,
  what the repository says about itself, and asking for a file that is closed.
- `src/dspace_tui/rows.py`: the list of names with their values that these screens and the submission form have.
- `src/dspace_tui/servers.py`, `home.py`, `search.py`, `communities.py` and `item.py`: one for each screen. `details.py` is
  the text about an item that some of them show, `browse.py` the lists of authors, titles and so on, and `finding.py` what has a handle, a DOI
  or a uuid.
- `src/dspace_tui/entities.py`: the kinds of items, what is related to an item and where the values from other items lead.
- `src/dspace_tui/waiting.py`: the submissions of everyone that wait, in a `SearchScreen` of their own, and what to do with
  many of them. The search says little about each one, so the rest comes after the list is there. `supervision.py` has the
  groups that follow one before it is sent. An order of DSpace doesn't say what it is for, so the permissions of the item do.
- `src/dspace_tui/checks.py`: what can be wrong in a value, and what it should be. It only suggests what has one right answer.
- `src/dspace_tui/changes.py`: changing the metadata of many items. What an item had is in a file before the server is told,
  and nothing changes when the value is not the one that the person saw. Whatever changes many items goes through here.
- `src/dspace_tui/checkup.py`: the screens of the check-up. `do_each` of `manage.py` does something with many things, one at a
  time, and can stop in the middle.
- `src/dspace_tui/same.py`: which items may be the same, from a small sketch of each one that the check-up keeps.
- `src/dspace_tui/joining.py`: what goes from one item to another, as steps that go to the file of the change, and how to undo
  each step. Withdrawing is always the last one, and nothing here deletes an item. A closed file never goes, because the other
  item can open it.
- `src/dspace_tui/repeated.py`: the screens to compare and join them.
- `src/dspace_tui/images.py`: the thumbnails, with the optional extra `images`. Without it, nothing else may change.
- `src/dspace_tui/styles.tcss`: the looks.

## Before a pull request
```
poetry run ruff format .
poetry run ruff check .
poetry run pytest -n auto
poetry run python scripts/check_licenses.py
```
- Work on a branch, and open a pull request to `main` with the milestone of its version. Don't stack pull requests. The
  maintainer reviews and merges them.
- Show pictures of the screens that changed, and update the ones in `docs`. The `add-screen` skill says how to make them.
- Update the README and the pages in `docs` when what the app does changes. `poetry run zensical build --strict` finds wrong
  links. The site has the pages of `main`, so describe only what the next version has.
- A new dependency needs a license compatible with MIT, and a good reason.
- The pull request with the main part of a version also sets its number in `pyproject.toml`. Don't create a release or publish
  to PyPI: the maintainer decides when.

## Releases of dependency updates
When the checks of an update of Dependabot pass, the CI starts `release-updates.yml`. It merges the update, and can make a
release by itself. These are the only releases that the maintainer doesn't make.
- It releases when `[project]` accepts other versions of what the package needs, extras included. An update of only
  `poetry.lock`, of the tests or of the actions changes nothing for who installs the package.
- `[project]` has the exact version of `dspace-client`. So each new version of the library that passes the checks makes a new
  version of the app, and people get the app with the library that it was tested with.
- `versioning-strategy` in `.github/dependabot.yml` is `increase-if-necessary`, which only changes a range that doesn't
  accept the new version. GitHub refuses the file when the value is `widen`, which Dependabot doesn't have for Python, and
  then there are no updates. The page of Dependabot in the dependency graph has the errors of the file.
- Write ranges as `>=1.0,<2.0`. In those, Dependabot keeps the old versions.
- Don't add a `[tool.poetry]` table to `pyproject.toml`. With it, Dependabot doesn't change the versions in `[project]`.
- It doesn't when the update can go out with a planned version: the version or the code in `main` was not released yet, or an
  open pull request has a newer version.
- The new number is the last release with one more in the last part. `main` is protected, so the workflow adds the number to
  the pull request of the update, the checks run again, and only then it merges and releases.
- That needs the secret `DEPENDABOT_BRANCH_KEY`, with the private part of a deploy key that can write. Without it, only the
  tag has the number and `main` stays behind. Then take the number of the next version from the
  [last release](https://github.com/vitorsilverio/dspace-tui/releases/latest), and not from `pyproject.toml`.
- `scripts/release_updates.py` decides, by comparing `main` with the last release. If something failed on the way, run the
  failed job again, or "Release updates" on `main`. If there is a release but the package is not on PyPI, run "Upload Python
  Package" on its tag.
- A pull request of Dependabot with a commit of someone else waits for the maintainer.
- The updates of the actions wait for the maintainer, because the token of a workflow may not change workflows.

## Skills
Step-by-step instructions for agents are in `.claude/skills`:
- `add-screen`: add a screen or a new part of the app.
- `update-dspace-client`: use a new version of the library.
- `update-angular`: follow what is new in the web interface, and keep the list of what is here.
