"""Going to something by its handle, its DOI or its uuid."""

import pytest

from dspace_tui.finding import ways_to_say


@pytest.mark.parametrize(
    "text, ways",
    [
        (" 123456789/42 ", ["123456789/42"]),
        ("hdl:123456789/42", ["123456789/42"]),
        ("https://hdl.handle.net/123456789/42", ["123456789/42"]),
        ("https://example.org/handle/123456789/42?mode=full", ["123456789/42"]),
        ("https://example.org/jspui/handle/123456789/42/", ["123456789/42"]),
        ("10.1234/abc.5", ["10.1234/abc.5", "doi:10.1234/abc.5"]),
        ("doi:10.1234/abc", ["doi:10.1234/abc"]),
        ("https://doi.org/10.1234/ABC", ["doi:10.1234/ABC"]),
    ],
)
def test_what_people_write(text, ways):
    assert ways_to_say(text) == ways


async def go_to(here, text: str) -> None:
    await here.press("g")
    await here.type(text)
    await here.press("enter")
    await here.pilot.pause(0.5)
    await here.settle()


async def test_opens_a_collection_by_its_handle(server, terminal):
    server.replies["/server/api/pid/find"] = (302, b"", {"Location": "/server/api/core/collections/collection-1"})
    async with terminal(server.url) as here:
        await go_to(here, "123456789/103")
        assert here.app.tab == "communities" and here.app.screen.current.uuid == "collection-1"


async def test_opens_the_item_of_a_file_by_its_uuid(server, terminal):
    uuid = "0f9a1c52-3b1f-4c55-9b70-5a7c1d2e3f40"
    item = server.replies["/server/api/core/items/item-25"][1]
    server.replies["/server/api/dso/find"] = (302, b"", {"Location": f"/server/api/core/bitstreams/{uuid}"})
    file = {
        "uuid": uuid,
        "name": "a.pdf",
        "type": "bitstream",
        "metadata": {},
        "sizeBytes": 1,
        "bundleName": "ORIGINAL",
    }
    server.replies[f"/server/api/core/bitstreams/{uuid}"] = (200, file)
    bundle = {"uuid": "ORIGINAL", "name": "ORIGINAL", "type": "bundle", "metadata": {}}
    server.replies[f"/server/api/core/bitstreams/{uuid}/bundle"] = (200, bundle)
    server.replies["/server/api/core/bundles/ORIGINAL/item"] = (200, item)
    async with terminal(server.url) as here:
        await go_to(here, f"https://example.org/bitstreams/{uuid}/download")
        assert "Item number 25" in here.text and "Files" in here.text


async def test_opens_an_item_with_an_address_of_its_own(server, terminal):
    item = server.replies["/server/api/core/items/item-25"][1]
    server.replies["/server/api/core/items/search/findByCustomURL"] = (
        200,
        lambda query: item if query["q"] == ["jane-doe"] else {},
    )
    async with terminal(server.url) as here:
        await go_to(here, "https://example.org/entities/person/jane-doe?tab=1")
        assert "Item number 25" in here.text and "Files" in here.text


async def test_nothing_with_that_name(server, terminal):
    async with terminal(server.url) as here:
        await go_to(here, "11111111-1111-1111-1111-111111111111")
        assert "The repository has nothing with this handle, DOI or uuid" in here.text
        await here.press("escape")
        assert "Recent submissions" in here.text
