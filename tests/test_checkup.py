import csv
import json
from contextlib import asynccontextmanager

import pytest
from conftest import an_item
from conftest import log_in
from managing import value

from dspace_tui import checkup
from dspace_tui.changes import History
from dspace_tui.checkup import excerpt
from dspace_tui.checkup import seen


@pytest.fixture
def items(server, managed):
    """Four items with something wrong, and twenty that are fine."""
    server.items = [
        an_item(1, dc_title=["On  light"], dc_subject=["Light", "Optics", "Light", "Waves"]),
        an_item(2, dc_title=["On \u200bwaves"], dc_date_issued=["[2019]"]),
        an_item(3, dc_title=["On sound"], dc_date_issued=["In press"], dc_language_iso=["en"]),
        an_item(4, dc_title=["Black &amp;  white"], dc_date_issued=["0202"]),
        *(an_item(number) for number in range(5, 25)),
    ]
    for item in server.items:
        managed.put(f"core/items/{item['uuid']}", item)
    return {item["uuid"]: item for item in server.items}


@pytest.fixture
def checking(server, terminal, items):
    """Opens the check-up of everything."""

    @asynccontextmanager
    async def opened(read: bool = True):
        async with terminal(server.url, size=(150, 60)) as here:
            await log_in(here)
            await here.press("5")
            await here.point("#sections", "Metadata check-up")
            await here.press("enter", "enter")
            if read:
                await here.point("#form", "Read the items")
                await here.press("enter")
            yield here

    return opened


def line(here, name: str) -> str:
    """What a row says after its name."""
    widget = here.app.screen.query_one("#form")
    return next(row.value for row in widget.rows if row.label.startswith(name))


def texts(item: dict, field: str) -> list[str]:
    return [one["value"] for one in item["metadata"].get(field, [])]


async def open_check(here, name: str) -> None:
    await here.point("#form", name)
    await here.press("enter")


async def test_counts_what_is_missing(server, checking):
    async with checking(read=False) as here:
        assert line(here, "A title") == "0"
        assert line(here, "A language") == "23"
        assert line(here, "Dates out of the search") == "3"
        assert "24 in all" in here.text
        # Only questions that the server answers by itself
        assert not any("size=100" in path and "administrativeView" in path for path in server.requests)
        await open_check(here, "A language")
        assert "Without a language" in here.text
        assert "1-20 of 23" in here.text


async def test_reads_every_item(checking):
    async with checking() as here:
        assert line(here, "Read the items again") == "24 read"
        assert line(here, "Extra spaces") == "3 in 3 items"
        assert line(here, "Codes of HTML") == "1 in 1 item"
        assert line(here, "Dates that are wrong") == "3 in 3 items"
        assert line(here, "Repeated values") == "1 in 1 item"
        assert line(here, "Broken accents") == "0"


async def test_what_was_read_stays(server, checking):
    async with checking() as here:
        await here.press("escape", "enter")
        assert line(here, "Read the items again") == "24 read"
        # The one of a community is another one
        await here.press("escape")
        await here.point("#records", "Theses")
        await here.press("enter")
        assert line(here, "Read the items to find more")


async def test_pauses_and_goes_on(server, checking, monkeypatch):
    monkeypatch.setattr(checkup, "PER_PAGE", 10)
    async with checking(read=False) as here:
        await here.point("#form", "Read the items")
        server.ready.clear()
        await here.pilot.press("enter")
        await here.pilot.pause()
        assert "p Pause" in " ".join(here.text.split())
        await here.pilot.press("p")
        server.ready.set()
        await here.settle()
        assert line(here, "Read the items to find more")
        await here.press("enter")
        assert line(here, "Read the items again") == "24 read"


async def test_a_problem_in_the_middle_keeps_what_was_read(server, checking, monkeypatch):
    monkeypatch.setattr(checkup, "PER_PAGE", 10)
    async with checking(read=False) as here:
        search = server.search
        path = "/server/api/discover/search/objects"
        pages = []

        def breaks(query):
            if query["size"] == ["10"]:
                pages.append(query)
                if len(pages) == 2:
                    raise ConnectionError
            return search(query)

        server.replies[path] = (200, breaks)
        await here.point("#form", "Read the items")
        await here.press("enter")
        assert line(here, "Go on reading the items") == "10 of 24"
        await here.point("#form", "Go on")
        await here.press("enter")
        assert line(here, "Read the items again") == "24 read"


async def test_corrects_only_after_a_yes(items, checking):
    async with checking() as here:
        await open_check(here, "Extra spaces")
        # The spaces are there to see
        assert "On··light → On light" in here.text
        await here.press("a", "ctrl+s")
        assert "Correct 3 values in 3 items" in here.text
        await here.press("escape")
        assert texts(items["item-1"], "dc.title") == ["On  light"]
        await here.press("ctrl+s", "enter")
        assert here.notices == ["3 of 3"]
        assert "Nothing more to correct here." in here.text
        assert [texts(items[f"item-{n}"], "dc.title") for n in (1, 2, 4)] == [
            ["On light"],
            ["On waves"],
            ["Black &amp; white"],
        ]
        await here.press("escape")
        assert line(here, "Extra spaces") == "0"
        # The other problem of this item is now about the new text
        await open_check(here, "Codes of HTML")
        assert "Black &amp; white → Black & white" in here.text


async def test_takes_away_the_repeated_values_and_puts_them_back(items, checking):
    async with checking() as here:
        await open_check(here, "Repeated values")
        assert "Light → nothing" in here.text
        await here.press("ctrl+s", "enter")
        assert texts(items["item-1"], "dc.subject") == ["Light", "Optics", "Waves"]
        await here.press("escape")
        await here.point("#form", "· Repeated values")
        assert "dc.subject: Light → nothing" in here.text
        await here.press("enter", "enter")
        assert texts(items["item-1"], "dc.subject") == ["Light", "Optics", "Light", "Waves"]
        assert "Changes that you made" not in here.text
        assert line(here, "Repeated values") == "1 in 1 item"


async def test_does_not_undo_over_the_change_of_someone_else(items, checking):
    async with checking() as here:
        await open_check(here, "Extra spaces")
        await here.press("a", "ctrl+s", "enter", "escape")
        items["item-1"]["metadata"]["dc.title"] = [value("On all light")]
        await here.point("#form", "· Extra spaces")
        await here.press("enter", "enter")
        assert texts(items["item-1"], "dc.title") == ["On all light"]
        assert texts(items["item-2"], "dc.title") == ["On \u200bwaves"]
        assert here.notices[-1] == "On light: Someone changed it meanwhile, so it stays as it is."
        assert line(here, "20") == "1 item"


async def test_does_not_correct_what_changed_meanwhile(items, checking):
    async with checking() as here:
        await open_check(here, "Extra spaces")
        items["item-1"]["metadata"]["dc.title"] = [value("On all light")]
        await here.point("#results", "On light")
        await here.press("ctrl+s", "enter")
        assert texts(items["item-1"], "dc.title") == ["On all light"]
        assert here.notices == ["On light: Someone changed it meanwhile, so it stays as it is."]
        await here.press("escape")
        assert "Changes that you made" not in here.text


async def test_writes_what_has_no_suggestion(items, checking):
    async with checking() as here:
        await open_check(here, "Dates that are wrong")
        assert "[2019] → 2019" in here.text
        await here.point("#results", "In press")
        await here.press("space")
        assert "There is no suggestion" in here.notices[0]
        await here.press("e")
        await here.type("later")
        await here.press("ctrl+s")
        assert "This would have the same problem." in here.text
        for _ in "later":
            await here.press("backspace")
        await here.type("2021")
        await here.press("ctrl+s")
        assert "In press → 2021" in here.text
        assert "1 marked" in here.text
        assert texts(items["item-3"], "dc.date.issued") == ["In press"]
        await here.press("ctrl+s", "enter")
        assert texts(items["item-3"], "dc.date.issued") == ["2021"]
        # The others are still there
        assert "0202" in here.text


async def test_nothing_changes_without_a_way_back(items, checking, monkeypatch):
    def fail(*_):
        raise PermissionError("No room for the file")

    monkeypatch.setattr(History, "start", fail)
    async with checking() as here:
        await open_check(here, "Extra spaces")
        await here.press("a", "ctrl+s", "enter")
        assert here.notices == ["No room for the file"]
        assert texts(items["item-1"], "dc.title") == ["On  light"]


async def test_a_refused_change_has_nothing_to_undo(server, checking, folder):
    server.broken.add("/server/api/core/items/item-1")
    async with checking() as here:
        await open_check(here, "Repeated values")
        await here.press("ctrl+s", "enter")
        assert here.notices == ["On light: The server answered 500: It broke"]
        assert not list(History.folder().glob("*"))


async def test_opens_the_item(checking):
    async with checking() as here:
        await open_check(here, "Extra spaces")
        await here.press("enter")
        assert "Files" in here.text


async def test_saves_the_problems(checking, folder):
    async with checking() as here:
        await open_check(here, "Dates that are wrong")
        await here.press("d")
        with (folder / "metadata-check-up.csv").open(encoding="utf-8-sig", newline="") as file:
            rows = [(row["Now"], row["Should be"]) for row in csv.DictReader(file)]
        assert rows == [("[2019]", "2019"), ("In press", ""), ("0202", "")]


async def test_how_much_each_field_is_used(checking, folder):
    async with checking() as here:
        await open_check(here, "How much each field")
        assert line(here, "dc.title") == "24"
        assert line(here, "dc.language.iso") == "1"
        await here.press("d")
        assert "dc.language.iso,1,0.0417" in (folder / "metadata-fields.csv").read_text(encoding="utf-8")
        await here.point("#form", "dc.language.iso")
        await here.press("enter")
        assert "On sound" in here.text
        assert "1-1 of 1" in here.text


async def test_the_check_up_of_a_collection(server, terminal, items):
    async with terminal(server.url, size=(150, 60)) as here:
        await log_in(here)
        await here.press("3", "enter", "down", "e")
        await here.point("OptionList", "Check its metadata")
        await here.press("enter")
        assert "Metadata check-up · [red]Physics" in here.text
        assert "2 in all" in here.text


def test_a_file_that_is_not_a_change(tmp_path):
    for number, text in enumerate(("", "{", "[]", '{"server": "x"}', '{"server": "x", "what": "", "when": ""}\n{}')):
        path = tmp_path / f"{number}.jsonl"
        path.write_text(text)
        assert History.load(path) is None


def test_reads_what_it_wrote(folder):
    history = History.start("https://one.example.org", "Dates")
    assert json.loads(history.path.read_text())["what"] == "Dates"
    # Nothing was changed yet
    assert not History.all_of("https://one.example.org")


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("a b", "a b"),
        (" a  b ", "·a··b·"),
        ("a\u00a0b\u200b", "a·b·"),
        (None, "nothing"),
        ("", "nothing"),
        ("  ", "··"),
    ],
)
def test_what_nobody_sees(text, shown):
    assert seen(text) == shown


def test_shows_where_long_texts_are_different():
    old, new = excerpt("x" * 100 + "a", "x" * 100 + "b", 30)
    assert old == "…" + "x" * 10 + "a"
    assert new == "…" + "x" * 10 + "b"
    assert excerpt("a", "b", 30) == ("a", "b")
