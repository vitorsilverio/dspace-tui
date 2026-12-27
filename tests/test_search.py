from conftest import asked


async def test_finds_and_opens(server, terminal):
    async with terminal(server.url) as here:
        await here.press("slash")
        await here.type("number 1")
        await here.press("enter")
        assert "1-10 of 10" in here.text
        assert "What item 10 is about." in here.text
        await here.press("down")
        assert "What item 11 is about." in here.text
        await here.press("enter")
        assert "Files" in here.text and "Item number 11" in here.text
        await here.press("escape")
        assert "1-10 of 10" in here.text


async def test_nothing_found(server, terminal):
    async with terminal(server.url, size=(80, 24)) as here:
        await here.press("slash")
        await here.type("nothing like this")
        await here.press("enter")
        assert "Nothing found." in here.text
        assert "fewer filters" in " ".join(here.text.split())


async def test_filters_go_on_and_off(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "tab", "down", "down", "enter")
        assert "Filters" in here.text
        assert "Authors: Roe, Richard" in here.text
        assert "1-12 of 12" in here.text
        # The cursor is on the filter that was added
        here.app.screen.query_one("#filters").highlighted = 1
        await here.press("enter")
        assert "Authors: Roe, Richard" not in here.text
        assert "1-20 of 25" in here.text


async def test_clears_the_filters(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "tab", "down", "down", "enter", "x")
        assert "1-20 of 25" in here.text


async def test_a_date_is_asked_as_the_server_wants_it(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "tab")
        filters = here.app.screen.query_one("#filters")
        filters.highlighted = next(
            index for index, chosen in enumerate(filters.messages) if "2010 - 2019" in getattr(chosen, "label", "")
        )
        await here.press("enter")
        assert asked(server, "/search/objects")[-1]["f.dateIssued"] == ["[2010 TO 2019],equals"]


async def test_shows_more_values(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "tab")
        assert "more…" in here.text
        await here.press("down", "down", "down", "enter")
        assert "Author 0" in here.text and "Author 20" in here.text
        assert "more…" not in here.text


async def test_sorts(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "escape", "s")
        assert "Most relevant" in here.text
        await here.press("down", "enter")
        assert "Items · Title" in here.text
        assert asked(server, "/search/objects")[-1]["sort"] == ["dc.title,asc"]
        await here.press("s", "escape")
        assert "Items · Title" in here.text


async def test_a_small_window_leaves_the_preview_out(server, terminal):
    async with terminal(server.url, size=(80, 24)) as here:
        await here.press("2")
        assert "Item number 01" in here.text
        assert "What item 1 is about." not in here.text


async def test_compares_the_values_of_a_field(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "escape", "f")
        assert "Search in a field" in here.text and "Title" in here.text and "has" in here.text
        await here.press("tab", "tab", "enter")
        assert "Value is missing." in here.text
        await here.type("number 1")
        await here.press("enter")
        assert "Title has: number 1" in here.text
        assert "1-10 of 10" in here.text
        assert asked(server, "/search/objects")[-1]["f.title"] == ["number 1,contains"]


async def test_finds_communities_and_collections(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "escape", "w")
        await here.point("OptionList", "Communities and collections")
        await here.press("enter")
        assert "Theses" in here.text and "Community" in here.text and "Item number" not in here.text
        assert asked(server, "/search/objects")[-1]["dsoType"] == ["community", "collection"]
        # The collection, in the tree
        await here.point("#results", "[red]Physics")
        await here.press("enter")
        await here.pilot.pause(0.5)
        await here.settle()
        assert here.app.tab == "communities"
        assert here.app.screen.current.uuid == "collection-1"
        # A search that comes from somewhere else is about items
        await here.press("f")
        assert "Item number" in here.text


async def test_the_other_searches_are_about_items(server, terminal):
    async with terminal(server.url) as here:
        await here.press("2", "escape", "w")
        await here.point("OptionList", "Everything")
        await here.press("enter")
        assert "1-20 of 28" in here.text and "Item number 01" in here.text
