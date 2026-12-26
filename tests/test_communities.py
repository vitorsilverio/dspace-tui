from conftest import asked


async def test_goes_down_the_tree(server, terminal):
    async with terminal(server.url) as here:
        await here.press("3")
        assert "Theses  2" in here.text
        assert "Archive" in here.text
        await here.press("space", "down")
        assert "[red]Physics  2" in here.text
        assert "1-2 of 2" in here.text
        assert asked(server, "/search/objects")[-1]["scope"] == ["collection-1"]
        await here.press("enter", "enter")
        assert "Item number 02" in here.text and "Files" in here.text


async def test_searches_inside(server, terminal):
    async with terminal(server.url) as here:
        await here.press("3", "space", "down", "f")
        assert "In: [red]Physics" in here.text
        assert "1-2 of 2" in here.text
        await here.type("01")
        await here.press("enter")
        assert "1-1 of 1" in here.text
        here.app.screen.query_one("#filters").focus()
        here.app.screen.query_one("#filters").highlighted = 1
        await here.press("enter")
        assert "In: [red]Physics" not in here.text


async def test_a_community_with_nothing_inside(server, terminal):
    async with terminal(server.url) as here:
        await here.press("3", "down", "space")
        assert "No items here yet." in here.text


async def test_a_repository_without_communities(server, terminal):
    server.replies["/server/api/core/communities/search/top"] = (200, {"_links": {}, "page": {"number": 0, "size": 20}})
    server.replies["/server/api/core/communities/search/top"][1]["page"] |= {"totalPages": 0, "totalElements": 0}
    async with terminal(server.url) as here:
        await here.press("3")
        assert "There are no communities yet" in here.text
        await here.press("enter", "f", "o")


async def test_a_community_that_the_server_refuses(server, terminal):
    error = {"timestamp": "2026-01-01T00:00:00Z", "status": 401, "error": "Unauthorized", "message": "No", "path": "/"}
    server.replies["/server/api/core/communities/community-1/subcommunities"] = (401, error)
    async with terminal(server.url) as here:
        await here.press("3", "space")
        assert here.notices == ["Only people who are logged in can see this. Press l to log in."]
