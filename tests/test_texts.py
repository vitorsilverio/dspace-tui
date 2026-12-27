import pytest
from depositing import value
from test_admin import open_section
from test_manage import values


@pytest.fixture
def site(server, running) -> dict:
    [found] = server.replies["/server/api/core/sites"][1]["_embedded"]["sites"]
    server.managing.put("core/sites/site-1", found)
    put = server.administering.put
    put("core/metadataschemas/2", "metadataschema", prefix="dspace", namespace="http://dspace.org/dspace")
    fields = [(2, "cms", "home-news"), (2, "cms", "footer"), (0, "rights", None)]
    for number, (schema, element, qualifier) in enumerate(fields, start=10):
        names = {"element": element, "qualifier": qualifier, "scopeNote": None}
        put(f"core/metadatafields/{number}", "metadatafield", _schema=schema, **names)
    return found


async def write(here, text: str, language: str) -> None:
    here.app.screen.query_one("TextArea").text = text
    here.app.screen.query_one("Input").value = language
    await here.press("ctrl+s")


async def test_only_has_the_texts_of_this_version(server, terminal, site):
    async with terminal(server.url) as here:
        await open_section(here, "Texts of the site")
        assert "News of the home page" in here.text
        assert "Header of the home page" not in here.text


async def test_writes_a_text_in_two_languages(server, terminal, site):
    async with terminal(server.url) as here:
        await open_section(here, "Texts of the site")
        await here.press("enter")
        assert "The site has no text of its own here" in here.text
        await here.press("a")
        await write(here, "", "en")
        assert "Write the text first" in here.text
        await write(here, "Closed on [red]Sunday", "en")
        await here.press("a")
        await write(here, "Fechado", "en")
        assert "There is a text in this language already" in here.text
        await write(here, "Fechado", "pt_BR")
        await here.point("OptionList", "en")
        await here.press("enter")
        await write(here, "Closed on [red]Monday", "en")
        assert values(site, "dspace.cms.home-news") == ["Closed on [red]Monday", "Fechado"]
        await here.press("down", "delete", "up", "enter")
        assert values(site, "dspace.cms.home-news") == ["Closed on [red]Monday"]
        await here.press("escape")
        assert "Ask everyone" not in here.text


async def test_does_not_write_over_what_someone_else_wrote(server, terminal, site):
    site["metadata"]["dspace.cms.footer"] = [value("Old")]
    async with terminal(server.url) as here:
        await open_section(here, "Texts of the site")
        await here.point("#records", "Footer")
        await here.press("enter", "enter")
        site["metadata"]["dspace.cms.footer"] = [value("Of someone else")]
        await write(here, "Mine", "")
        assert "Someone else changed" in here.text
        assert values(site, "dspace.cms.footer") == ["Of someone else"]


async def test_asks_everyone_to_accept_a_new_agreement(server, terminal, site, running):
    async with terminal(server.url) as here:
        await open_section(here, "Texts of the site")
        await here.point("#records", "User agreement")
        await here.press("enter", "a")
        await write(here, "Be kind", "")
        assert values(site, "dc.rights") == ["Be kind"]
        assert not running.sent
        await here.press("up", "enter")
    [sent] = running.sent
    assert "dspace.agreements.end-user" in sent
