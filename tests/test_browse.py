"""Going through the lists of the repository."""

from conftest import asked


async def browse(here, name: str, *keys: str) -> None:
    await here.press(*keys, "b")
    await here.point("OptionList", name)
    await here.press("enter")
    await here.pilot.pause(0.3)
    await here.settle()


async def wait(here) -> None:
    await here.pilot.pause(0.3)
    await here.settle()


async def test_the_authors_and_the_items_of_each(server, terminal):
    async with terminal(server.url) as here:
        await here.press("b")
        # The names of the ones that a repository added are only made readable
        assert "Dates issued" in here.text and "Journal volume" in here.text and "Geo" not in here.text
        await here.press("escape")
        await browse(here, "Authors")
        assert "Doe, Jane" in here.text and "1-20 of 25" not in here.text
        jane = sum("Doe, Jane" in str(item) for item in server.items)
        assert f"1-{jane} of {jane}" in here.text
        await here.press("enter", "enter")
        assert "Files" in here.text
        # Back to the items, to the authors and to the home page
        await here.press("escape", "escape")
        assert here.app.screen.focused.id == "values"
        await here.press("escape")
        assert "Recent submissions" in here.text


async def test_the_titles_from_a_letter_and_backwards(server, terminal):
    async with terminal(server.url) as here:
        await browse(here, "Titles")
        assert here.text.index("Item number 01") < here.text.index("Item number 02")
        await here.press("s")
        assert "Item number 25" in here.text and "Item number 01" not in here.text
        await here.press("f")
        await here.type("item number 1")
        await here.press("enter")
        assert "1-10 of 10" in here.text and "Item number 19" in here.text
        await here.press("f", "x", "enter")
        assert "Nothing starts with this." in here.text


async def test_the_newest_dates_first(server, terminal):
    async with terminal(server.url) as here:
        await browse(here, "Dates issued")
        assert asked(server, "/browses/dateissued/items")[-1]["sort"] == ["default,DESC"]
        # The item of the cursor, at the right side
        assert "Item number 25" in here.app.screen.query_one("#preview Static").content.plain
        # Another list takes the place of this one
        await browse(here, "Authors")
        await here.press("escape")
        assert "Recent submissions" in here.text


async def test_the_pages_of_a_list(server, terminal):
    for number, item in enumerate(server.items * 3):
        server.items.append({**item, "uuid": f"more-{number}"})
    async with terminal(server.url) as here:
        await browse(here, "Titles")
        assert "1-50 of 100" in here.text
        await here.press("n")
        assert "51-100 of 100" in here.text


async def test_the_categories_as_a_tree(server, terminal):
    async with terminal(server.url) as here:
        await browse(here, "Subject categories")
        assert "NATURAL SCIENCES" in here.text and "Physics" not in here.text and "Reverse" not in here.text
        await here.press("down", "space", "down")
        await wait(here)
        assert "Physics" in here.text
        assert asked(server, "/search/objects")[-1]["f.subject"] == ["Categories::Physics,equals"]


async def test_only_in_a_collection(server, terminal):
    async with terminal(server.url) as here:
        await browse(here, "Titles", "3", "space", "down")
        assert "Titles · [red]Physics" in here.text
        assert asked(server, "/browses/title/items")[-1]["scope"] == ["collection-1"]


async def test_a_problem_with_the_lists(server, terminal):
    server.replies["/server/api/discover/browses"] = (500, {})
    async with terminal(server.url) as here:
        await here.press("2", "tab", "b")
        assert "Browse by" in here.text
