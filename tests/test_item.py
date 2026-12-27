import pytest

from dspace_tui.item import free_path


async def test_shows_the_item(server, terminal):
    async with terminal(server.url) as here:
        await here.press("enter")
        for text in ("Item number 25", "What item 25 is about.", "thesis.pdf", "1.5 kB", "[red]Physics", "Open access"):
            assert text in here.text
        await here.press("m")
        assert "dc.contributor.author" in here.text
        await here.press("m", "r")
        assert "dc.contributor.author" not in here.text
        await here.press("escape")
        assert "Recent submissions" in here.text


async def test_downloads_without_replacing_anything(server, terminal, folder):
    (folder / "thesis.pdf").write_text("mine")
    async with terminal(server.url) as here:
        await here.press("enter", "d")
        assert here.notices == [str(folder / "thesis (1).pdf")]
    assert (folder / "thesis.pdf").read_text() == "mine"
    assert (folder / "thesis (1).pdf").read_bytes() == b"x" * 1500
    assert not list(folder.glob(".dspace-tui-*"))


async def test_a_download_that_fails_leaves_nothing_behind(server, terminal, folder):
    server.replies.pop("/server/api/core/bitstreams/file-1/content")
    async with terminal(server.url) as here:
        await here.press("enter", "enter")
        assert here.notices == ["The server doesn't have this."]
    assert [path.name for path in folder.iterdir()] == ["config"]


async def test_a_download_goes_on_after_leaving_the_item(server, terminal, folder):
    async with terminal(server.url) as here:
        await here.press("enter")
        server.ready.clear()
        await here.pilot.press("d", "d", "escape")
        await here.pilot.pause()
        assert "Recent submissions" in here.text
        server.ready.set()
        await here.settle()
        # The second time that the key was pressed, it was already on its way
        assert here.notices == [str(folder / "thesis.pdf")]
    assert (folder / "thesis.pdf").read_bytes() == b"x" * 1500


async def test_closing_the_app_leaves_no_half_of_a_file(server, terminal, folder):
    async with terminal(server.url) as here:
        await here.press("enter")
        server.ready.clear()
        await here.pilot.press("d")
        [download] = here.app.downloads.values()
        (download.place / "file").write_text("half")
        download.show_progress(4, 1500)
        # It is drawn a few times in a second, and a busy computer takes longer
        for _ in range(50):
            await here.pilot.pause(0.1)
            if "4 B" in here.text:
                break
        assert "4 B" in here.text
    assert [path.name for path in folder.iterdir()] == ["config"]


async def test_an_item_without_files(server, terminal):
    server.replies["/server/api/core/items/item-25/bundles"][1]["_embedded"]["bundles"].clear()
    server.replies.pop("/server/api/core/items/item-25/accessStatus")
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "This item has no files" in here.text
        assert "[red]Physics" in here.text
        await here.press("d")
        assert here.notices == []


async def test_opens_its_page_in_the_browser(server, terminal, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda address: opened.append(address) or True)
    async with terminal(server.url) as here:
        await here.press("enter", "o", "y")
        assert opened == ["https://repository.example.org/handle/123456789/25"]
        assert here.app.clipboard == "https://repository.example.org/handle/123456789/25"


@pytest.mark.parametrize(
    "name, saved",
    [
        ("thesis.pdf", "thesis.pdf"),
        ("../../etc/passwd", "_.._etc_passwd"),
        ("C:\\Windows\\x.dll", "C__Windows_x.dll"),
        ("a\x1b[2J\nb.txt", "a[2J b.txt"),
        ("..", "file"),
        ("", "file"),
        ("x" * 300, "x" * 200),
    ],
)
def test_a_file_stays_in_the_folder(tmp_path, name, saved):
    assert free_path(tmp_path, name) == tmp_path / saved
