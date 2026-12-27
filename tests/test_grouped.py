"""The fields of a submission that have others inside."""

import pytest
from conftest import log_in
from depositing import form_field

from dspace_tui.details import NOTHING

EDITOR, PLACE, ROLE = "dc.contributor.editor", "oairecerif.editor.affiliation", "local.role"


@pytest.fixture
def editors(server, terminal):
    """Opens a submission whose form has editors, each with an affiliation and a role."""
    from contextlib import asynccontextmanager

    fields = server.depositing.fields = [form_field("Editors", EDITOR, kind="inline-group", repeatable=True)]
    submission = server.depositing.add(1, dc_title="On light")

    @asynccontextmanager
    async def opened(**metadata):
        submission["sections"]["describe"] |= {
            name: [{"value": value, "place": place} for place, value in enumerate(values)]
            for name, values in {EDITOR: metadata.get("names"), PLACE: metadata.get("places")}.items()
            if values
        }
        async with terminal(server.url) as here:
            await log_in(here)
            await here.press("4", "enter")
            here.section, here.fields = submission["sections"]["describe"], fields
            yield here

    return opened


def saved(here, name: str) -> list[str]:
    return [value["value"] for value in here.section.get(name, [])]


async def fill_in(here, label: str, text: str) -> None:
    await here.point("FormList", label)
    await here.press("enter")
    await here.type(text)
    await here.press("enter")


async def test_adds_entries(editors):
    async with editors() as here:
        await here.press("enter", "enter")
        await fill_in(here, "Affiliation", "Institute of Light")
        # The name is what the entry is about
        await here.press("ctrl+s")
        assert "Fill in this one first: Editor." in here.text
        await fill_in(here, "Editor", "Ray, Lia")
        await here.point("FormList", "Role")
        await here.press("enter")
        await here.point("OptionList", "Book")
        await here.press("enter")
        await here.press("ctrl+s")
        assert "Ray, Lia" in here.text and "Institute of Light · Book" in here.text
        assert saved(here, EDITOR) == []
        await here.point("FormList", "+ Add one")
        await here.press("enter")
        await fill_in(here, "Editor", "Zimmer, Zoe")
        await here.press("ctrl+s", "ctrl+s")
        assert "Ray, Lia (Institute of Light · Book); Zimmer, Zoe" in here.text
        assert saved(here, EDITOR) == ["Ray, Lia", "Zimmer, Zoe"]
        # The places say what goes with what
        assert saved(here, PLACE) == ["Institute of Light", NOTHING]
        assert saved(here, ROLE) == ["Book", NOTHING]


async def test_changes_moves_and_removes(editors):
    async with editors(names=["One", "Two", "Three"], places=["First", NOTHING]) as here:
        assert "One (First); Two; Three" in here.text
        await here.press("enter", "shift+down", "shift+down")
        # It is the last one
        await here.press("shift+down")
        await here.press("enter")
        await fill_in(here, "Affiliation", " place")
        await here.press("ctrl+s", "home", "delete", "ctrl+s")
        assert saved(here, EDITOR) == ["Three", "One"]
        assert saved(here, PLACE) == [NOTHING, "First place"]
        await here.press("enter", "delete", "delete", "ctrl+s")
        assert EDITOR not in here.section and PLACE not in here.section


async def test_leaves_without_saving(editors):
    async with editors(names=["One"]) as here:
        await here.press("enter", "delete", "escape")
        assert "What you wrote here is not saved." in here.text
        await here.press("up", "enter")
        assert saved(here, EDITOR) == ["One"]


async def test_only_one_when_it_does_not_repeat(server, editors):
    async with editors(names=["One"]) as here:
        here.fields[0]["repeatable"] = False
        await here.press("r", "enter")
        assert "One" in here.text and "+ Add one" not in here.text


async def test_a_server_that_does_not_take_them(server, editors):
    server.replies["/server/api"][1]["dspaceVersion"] = "DSpace 9.1"
    async with editors() as here:
        await here.press("enter")
        assert here.app.screen.query("#form")


async def test_a_group_that_the_server_does_not_explain(server, editors):
    server.depositing.fields[0]["selectableMetadata"][0]["metadata"] = "dc.contributor.other"
    async with editors() as here:
        await here.point("#form", "Editors")
        assert "Only in the web" in here.text
        await here.press("enter")
        assert here.app.screen.query("#form")
