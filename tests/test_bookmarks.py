"""Coming back to items, collections, searches and lists, and naming the servers."""

import json
from pathlib import Path

import pytest
from conftest import asked
from conftest import log_in

from dspace_tui import bookmarks
from dspace_tui import settings as kept
from dspace_tui.settings import Bookmark
from dspace_tui.settings import Settings


def has(server, uuid: str, kind: str = "collections") -> None:
    """The server finds something by its uuid."""
    server.replies["/server/api/dso/find"] = (302, b"", {"Location": f"/server/api/core/{kind}/{uuid}"})


async def keep(here) -> None:
    await here.press("asterisk")
    assert "Add to the bookmarks" in here.text
    await here.press("enter")
    assert here.notices[-1] == "It is in your bookmarks."


async def come_back(here, name: str) -> None:
    await here.press("B")
    await here.point("BookmarkList", name)
    await here.press("enter")
    await here.settle()


def saved(server, folder: Path) -> list[dict]:
    return json.loads((folder / "config" / "settings.json").read_text())["bookmarks"][server.url]


async def test_an_item_stays_for_the_next_time(server, terminal, folder):
    async with terminal(server.url) as here:
        await here.press("B")
        assert "No bookmarks here yet." in here.text
        await here.press("escape", "enter")
        await keep(here)
        await here.press("escape")
    assert saved(server, folder) == [{"name": "Item number 25", "kind": "item", "id": "item-25"}]
    has(server, "item-25", "items")
    async with terminal(server.url) as here:
        await come_back(here, "Item number 25")
        assert "thesis.pdf" in here.text
        # The same place again only changes the name
        await here.press("asterisk")
        assert "Rename the bookmark" in here.text and "It is already there." in here.text
        here.app.screen.query_one("Input").value = "The good one"
        await here.press("enter")
        assert [one["name"] for one in saved(server, folder)] == ["The good one"]


async def test_a_collection_of_the_tree(server, terminal):
    has(server, "collection-1")
    async with terminal(server.url) as here:
        await here.app.show_in_tree(await here.app.client.get_collection("collection-1"))
        await here.settle()
        await keep(here)
        await here.press("1")
        await come_back(here, "Physics")
        assert here.app.tab == "communities" and here.app.screen.current.uuid == "collection-1"


async def test_a_search_with_everything_that_it_had(server, terminal, folder):
    has(server, "collection-1")
    async with terminal(server.url) as here:
        here.app.find_in(await here.app.client.get_collection("collection-1"))
        await here.settle()
        await here.type("number")
        await here.press("enter")
        await here.point("#filters", "Doe, Jane")
        await here.press("enter", "escape", "s")
        await here.point("OptionList", "Title")
        await here.press("enter")
        before = asked(server, "/search/objects")[-1]
        await keep(here)
        [bookmark] = saved(server, folder)
        assert bookmark["name"].startswith("number · ") and bookmark["in"]["id"] == "collection-1"
        await here.press("escape", "x")
        await here.press("1")
        await come_back(here, "number")
        assert here.app.tab == "search"
        assert asked(server, "/search/objects")[-1] == before
        assert here.app.screen.query_one("#query").value == "number"
        await here.press("B")
        assert "Search · “number”" in here.text


async def test_the_same_search_has_other_words_later(server, terminal):
    """Nothing of what was open stays."""
    async with terminal(server.url) as here:
        await here.press("2", "escape")
        await keep(here)
        await here.press("slash")
        await here.type("number 1")
        await here.press("enter")
        await come_back(here, "Items")
        assert here.app.screen.query_one("#query").value == ""
        assert "1-20 of 25" in here.text


async def test_a_list_from_a_letter(server, terminal, folder):
    async with terminal(server.url) as here:
        await here.press("b")
        await here.point("OptionList", "Titles")
        await here.press("enter", "s", "f")
        await here.type("item number 1")
        await here.press("enter")
        before = asked(server, "/browses/title/items")[-1]
        await keep(here)
        assert saved(server, folder)[0]["name"] == "Titles · item number 1"
        await here.press("escape")
        await come_back(here, "Titles")
        assert asked(server, "/browses/title/items")[-1] == before
        assert "1-10 of 10" in here.text


async def test_an_author_of_the_list(server, terminal, folder):
    async with terminal(server.url) as here:
        await here.press("b")
        await here.point("OptionList", "Authors")
        await here.press("enter")
        await here.pilot.pause(0.3)
        await here.press("enter")
        await keep(here)
        assert saved(server, folder) == [
            {"name": "Authors · Doe, Jane", "kind": "list", "list": "author", "starts": "Doe, Jane"}
        ]


@pytest.mark.parametrize("answer", [(404, {"status": 404}), (302, b"", {"Location": "/server/api/core/items/gone"})])
async def test_what_is_not_there_any_more(server, terminal, folder, answer):
    async with terminal(server.url) as here:
        await here.press("enter")
        await keep(here)
        await here.press("escape")
        server.replies["/server/api/dso/find"] = answer
        await come_back(here, "Item number 25")
        assert "The repository doesn't have it any more." in here.text
        await here.press("enter", "B")
        assert "No bookmarks here yet." in here.text


async def test_what_the_person_may_not_see_stays(server, terminal):
    async with terminal(server.url) as here:
        await here.press("enter")
        await keep(here)
        await here.press("escape")
        server.replies["/server/api/dso/find"] = (401, {"status": 401})
        await come_back(here, "Item number 25")
        assert here.notices[-1] == "Only people who are logged in can see this. Press l to log in."
        await here.press("B")
        assert "Item number 25" in here.text


async def test_there_is_nothing_to_keep_on_the_home_page(server, terminal):
    async with terminal(server.url) as here:
        await here.press("asterisk")
        assert here.notices == [
            "Open an item, a community, a collection, a search or a list from A to Z to bookmark it."
        ]


async def test_finds_renames_and_removes(server, terminal, folder):
    async with terminal(server.url) as here:
        for number in range(12):
            here.app.settings.keep(server.url, Bookmark(f"Study {number}", "item", {"id": f"item-{number}"}))
        await here.press("B", "slash")
        await here.type("study 7")
        await here.press("enter")
        assert "Study 7" in here.text and "Study 8" not in here.text
        await here.press("e")
        here.app.screen.query_one("Input").value = "Study 7, the long one"
        await here.press("enter")
        assert "Study 7, the long one" in here.text
        await here.press("delete", "enter")
        assert "Nothing here with these words." in here.text
        assert len(saved(server, folder)) == 11


async def test_waiting_submissions_and_what_the_check_up_found(server, terminal, folder):
    where = {"filters": [{"field": "author", "how": "equals", "value": "Doe", "label": "Author: Doe"}], "words": "a"}
    async with terminal(server.url) as here:
        await log_in(here)
        for kind, within in (("waiting", {}), ("found", {"within": "-dc.type:*"}), ("related", {"within": "x:1"})):
            bookmark = Bookmark(kind, kind, {"heading": f"The {kind}", **within, **where})
            here.app.settings.keep(server.url, bookmark)
            await come_back(here, kind)
            assert here.app.screen.KEPT_AS == kind and f"The {kind}" in here.text
            assert "Author: Doe" in here.text
            # It is the same when it is kept again
            assert here.app.screen.bookmark().is_same_as(bookmark)
            await here.press("escape")


@pytest.mark.parametrize(
    "bookmark, message",
    [
        (Bookmark("a", "item", {}), bookmarks.MISTAKE),
        (Bookmark("a", "search", {"filters": 3}), bookmarks.MISTAKE),
        (Bookmark("a", "search", {"filters": [{"field": 1}]}), bookmarks.MISTAKE),
        (Bookmark("a", "search", {"in": "x"}), bookmarks.MISTAKE),
        (Bookmark("a", "list", {}), bookmarks.MISTAKE),
        (Bookmark("a", "dream", {"in": 3}), "Another version of dspace-tui made this bookmark"),
    ],
)
async def test_a_bookmark_changed_by_hand(server, terminal, bookmark, message):
    async with terminal(server.url) as here:
        here.app.settings.keep(server.url, bookmark)
        await come_back(here, "a")
        assert message in here.notices[-1]


async def test_names_cannot_control_the_terminal(server, terminal):
    where = {"filters": [{"label": "\x1b]0;x\x07[red]y[/]"}], "words": "\x1b[2J", "in": {"name": "\x07"}}
    async with terminal(server.url) as here:
        here.app.settings.keep(server.url, Bookmark("\x1b]0;hacked\x07[red]It[/]", "search", where))
        await here.press("B")
        assert "]0;hacked[red]It[/]" in here.text and "\x1b" not in here.text


# The file


async def test_a_server_with_another_name(server, terminal, folder):
    async with terminal(server.url) as here:
        await here.press("c", "e")
        here.app.screen.query_one("Input").value = "Our tests"
        await here.press("enter")
        assert "Our tests" in here.text
        await here.press("escape")
        assert "Our tests" in here.text and "Test repository" not in here.app.screen.query_one("#server-name").content
    async with terminal(None) as here:
        assert "Our tests" in here.text
        # The name of the server is there again when this one is taken out
        await here.press("e")
        here.app.screen.query_one("Input").value = ""
        await here.press("enter")
        assert "Test repository" in here.text and Settings.load().names == {}


async def test_forgets_a_server_with_bookmarks_only_after_a_yes(server, terminal):
    async with terminal(server.url) as here:
        here.app.settings.keep(server.url, Bookmark("a", "item", {"id": "1"}))
        await here.press("c")
        assert "1 bookmark" in here.text
        await here.press("delete")
        assert "Its bookmarks go too (1)." in here.text
        await here.press("enter")
        assert Settings.load().of(server.url)
        await here.press("delete", "up", "enter")
        assert Settings.load().servers == {} and Settings.load().bookmarks == {}


def write(text: str, encoding: str = "utf-8") -> None:
    Settings.path().parent.mkdir(exist_ok=True)
    Settings.path().write_bytes(text.encode(encoding))


GOOD = {"name": "a", "kind": "item", "id": "1"}


@pytest.mark.parametrize(
    "data, bookmarks",
    [
        ({"bookmarks": {"x": [GOOD, {"name": "no kind"}, 3, None, {"name": 1, "kind": "item"}]}}, 1),
        ({"bookmarks": {"x": GOOD}}, 0),
        ({"bookmarks": [GOOD]}, 0),
        ({"names": 3, "bookmarks": {"x": [GOOD]}}, 1),
    ],
)
def test_keeps_what_can_be_read_and_a_copy_of_the_rest(data, bookmarks):
    text = json.dumps({"servers": {"x": "X"}, "theme": "nord", **data})
    write(text)
    found = Settings.load()
    assert found.had_mistake and found.theme == "nord" and found.name_of("x") == "X"
    assert len(found.of("x")) == bookmarks
    found.remember("y", "Y")
    assert Settings.copy_path().read_text() == text
    assert list(Settings.load().servers) == ["y", "x"] and not Settings.load().had_mistake


async def test_says_that_the_file_has_a_mistake(server, terminal):
    write('{"servers": {"x": "X"},}')
    async with terminal(server.url) as here:
        assert "settings-with-a-mistake.json" in here.notices[0]
    assert Settings.copy_path().read_text() == '{"servers": {"x": "X"},}'


def test_reads_what_the_notepad_of_windows_writes():
    write('{"servers": {"x": "São Paulo"}, "theme": "nord"}', "utf-8-sig")
    assert Settings.load().name_of("x") == "São Paulo" and not Settings.load().had_mistake
    write('{"servers": {}, "theme": "nord"}', "utf-16")
    assert Settings.load().had_mistake


def test_two_windows_do_not_lose_the_bookmarks_of_each_other():
    one, other = Settings.load(), Settings.load()
    one.keep("x", Bookmark("a", "item", {"id": "1"}))
    other.keep("x", Bookmark("b", "item", {"id": "2"}))
    one.remember("y", "Y")
    assert [bookmark.name for bookmark in Settings.load().of("x")] == ["a", "b"]


async def test_says_when_it_can_not_be_saved(server, terminal, monkeypatch, tmp_path):
    (tmp_path / "file").write_text("")
    async with terminal(server.url) as here:
        await here.press("enter")
        monkeypatch.setattr(kept, "user_config_path", lambda *args, **options: tmp_path / "file" / "config")
        await here.press("asterisk", "enter")
        assert "The file could not be" in here.text
