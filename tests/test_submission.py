from datetime import date

import pytest
from conftest import log_in
from depositing import value


@pytest.fixture
def form(server, terminal):
    """Opens a submission in the app."""
    from contextlib import asynccontextmanager

    submission = server.depositing.add(1, dc_title="On light")

    @asynccontextmanager
    async def opened(size=(150, 50)):
        async with terminal(server.url, size=size) as here:
            await log_in(here)
            await here.press("4", "enter")
            here.sections = submission["sections"]
            yield here

    return opened


def saved(here, name: str) -> list[str]:
    return [value["value"] for value in here.sections["describe"].get(name, [])]


async def test_shows_the_form(form):
    async with form() as here:
        for text in ("Title *", "On light", "2 things are missing", "Add at least one file", "You have to grant it"):
            assert text in here.text
        assert "Physics papers" in here.text
        assert "Creative Commons license" in here.text


async def test_a_step_that_this_app_does_not_have(server, form):
    server.depositing.steps.append(("sample", "sample", None, None))
    async with form() as here:
        assert "Sample" in here.text
        assert "Only in the web interface" in here.text


async def test_fields_for_some_types_only(form):
    async with form() as here:
        assert "Edition" not in here.text
        await here.point("#form", "Type")
        await here.press("enter")
        await here.point("OptionList", "Book")
        await here.press("enter")
        await here.point("OptionList", "Thesis")
        await here.press("enter", "ctrl+s")
        assert saved(here, "dc.type") == ["Book", "Thesis"]
        assert "Edition" in here.text


async def test_changes_a_value(form):
    async with form() as here:
        await here.point("#form", "Title")
        await here.press("enter")
        # What was there stays, and the cursor is after it
        await here.type(" and shadow")
        await here.press("enter")
        assert saved(here, "dc.title") == ["On light and shadow"]
        assert "On light and shadow" in here.text


async def test_empties_a_value(form):
    async with form() as here:
        await here.point("#form", "Title")
        await here.press("enter", "ctrl+u", "enter")
        assert saved(here, "dc.title") == []
        assert "Missing" in here.text


async def test_many_values_in_lines(form):
    async with form() as here:
        await here.point("#form", "Author")
        await here.press("enter")
        await here.type("Doe, Jane")
        await here.press("enter")
        await here.type("Roe, Richard")
        await here.press("ctrl+s")
        assert saved(here, "dc.contributor.author") == ["Doe, Jane", "Roe, Richard"]


async def test_leaves_without_saving_only_after_a_yes(form):
    async with form() as here:
        await here.point("#form", "Abstract")
        await here.press("enter")
        await here.type("Lost")
        await here.press("escape")
        assert "What you wrote here is not saved." in here.text
        await here.press("enter")
        assert "Lost" in here.text
        await here.press("escape", "up", "enter")
        assert "Lost" not in here.text
        assert saved(here, "dc.description.abstract") == []


async def test_a_wrong_date(form):
    async with form() as here:
        await here.point("#form", "Date of Issue")
        await here.press("enter")
        await here.type("May 2026")
        await here.press("enter")
        assert "Write the date as" in here.text
        await here.press("ctrl+u")
        await here.type("2026-05")
        await here.press("enter")
        assert saved(here, "dc.date.issued") == ["2026-05"]


async def test_kinds_of_identifiers(form):
    async with form() as here:
        await here.point("#form", "Identifiers")
        await here.press("enter")
        await here.type("1234")
        await here.press("ctrl+s")
        assert "such as ISSN: 1234-5678" in here.text
        await here.press("ctrl+u")
        await here.type("isbn: 978-1")
        await here.press("ctrl+s")
        assert saved(here, "dc.identifier.isbn") == ["978-1"]
        assert "ISBN: 978-1" in here.text


async def test_one_value_of_a_list(form):
    async with form() as here:
        await here.point("#form", "Language")
        await here.press("enter")
        await here.type("art")
        assert "Thesis" not in here.text
        await here.press("enter", "down", "enter")
        assert saved(here, "dc.language.iso") == ["Article"]
        await here.press("enter")
        await here.point("OptionList", "(none)")
        await here.press("enter")
        assert saved(here, "dc.language.iso") == []


async def test_suggestions(form):
    async with form() as here:
        await here.point("#form", "Subject")
        await here.press("enter")
        await here.type("opt")
        await here.pilot.pause(0.4)
        await here.settle()
        assert "Optics  Physics" in here.text
        await here.press("tab", "down", "enter", "ctrl+s")
        (subject,) = here.sections["describe"]["dc.subject"]
        assert (subject["value"], subject["authority"]) == ("Physics::Optics", "optics-1")


async def test_a_change_that_the_server_refuses(server, form):
    server.broken.add("/server/api/submission/workspaceitems/1")
    async with form() as here:
        await here.point("#form", "Title")
        await here.press("enter")
        await here.type("!")
        await here.press("enter")
        assert "The server answered 500: It broke" in here.text
        assert "On light!" in here.text


async def test_adds_and_removes_a_file(form, tmp_path):
    (tmp_path / "data.csv").write_text("a,b")
    async with form() as here:
        await here.press("u")
        await here.type("/nowhere")
        await here.press("enter")
        assert "There is no such file on this computer." in here.text
        here.app.screen.query_one("Input").value = str(tmp_path / "data.csv")
        await here.press("enter")
        assert here.notices[-1] == "data.csv"
        assert "Add at least one file" not in here.text
        await here.point("#form", "data.csv")
        await here.press("delete", "up", "enter")
        assert here.sections["upload"]["files"] == []


async def test_describes_a_file_and_says_who_can_open_it(server, form):
    async with form() as here:
        here.sections["upload"]["files"].append(server.depositing.a_file("thesis.pdf"))
        await here.press("r")
        await here.point("#form", "thesis.pdf")
        await here.press("enter")
        await here.point("OptionList", "Description")
        await here.press("enter")
        await here.type("Final")
        await here.press("enter")
        (file,) = here.sections["upload"]["files"]
        assert file["metadata"]["dc.description"][0]["value"] == "Final"

        await here.press("enter")
        await here.point("OptionList", "Who can open it")
        await here.press("enter")
        await here.point("OptionList", "from a day on")
        await here.press("enter")
        await here.type("2031-01-01")
        await here.press("enter")
        assert "The repository accepts until 2030-12-31." in here.text
        await here.press("ctrl+u")
        await here.type("2030-01-01")
        await here.press("enter")
        condition = file["accessConditions"][0]
        assert (condition["name"], condition["startDate"]) == ("embargo", "2030-01-01")
        assert f"Everyone, from {date(2030, 1, 1)}" in here.text

        await here.press("enter")
        await here.point("OptionList", "Open it first")
        await here.press("enter")
        assert "opens first" in here.text


async def test_who_can_open_the_item(form):
    async with form() as here:
        await here.point("#form", "As in the collection")
        await here.press("enter")
        await here.point("OptionList", "Everyone")
        await here.press("enter")
        assert here.sections["access"]["accessConditions"][0]["name"] == "openaccess"
        await here.point("#form", "In the searches")
        await here.press("enter")
        assert here.sections["access"]["discoverable"] is False
        assert "No, only for who has its address" in here.text


async def test_the_license_is_only_granted_by_the_person(form):
    async with form(size=(80, 24)) as here:
        await here.point("#form", "Not granted")
        await here.press("enter")
        assert "Line 1 of the license" in here.text
        await here.press("pagedown")
        assert "Line 1 of the license" not in here.text
        await here.press("enter")
        assert here.sections["license"]["granted"] is False
        await here.press("enter", "up", "enter")
        assert here.sections["license"]["granted"] is True
        assert "Granted" in here.text


async def test_sends_it(server, form):
    async with form() as here:
        await here.press("ctrl+s")
        assert here.notices == ["Something is still missing. It is marked with ✕."]
        assert "Send this submission" not in here.text
        here.sections["license"]["granted"] = True
        here.sections["upload"]["files"].append(server.depositing.a_file("thesis.pdf"))
        await here.press("r")
        assert "Ready. Press ctrl+s to send it" in here.text
        await here.press("ctrl+s")
        assert "It goes to Physics papers" in here.text
        await here.press("enter")
        assert here.notices[-1] == "It waits for a review now."
        assert "In review" in here.text


async def test_sends_it_to_a_collection_without_a_review(server, form):
    server.depositing.has_review = False
    async with form() as here:
        here.sections["license"]["granted"] = True
        here.sections["upload"]["files"].append(server.depositing.a_file("thesis.pdf"))
        await here.press("r", "ctrl+s", "enter")
        assert here.notices[-1] == "It is in the repository now."


async def test_says_why_it_was_sent_back(server, form):
    server.depositing.history = [
        "Submitted by Jane Doe on 2026-12-26T03:46:16Z",
        "Step: reviewstep - action:reviewaction Rejected by Richard Roe (roe@example.org), reason: Add the data on "
        "2026-12-26T03:46:16Z (GMT)",
    ]
    async with form() as here:
        assert "Sent back by a reviewer" in here.text
        assert "Add the data" in here.text
        assert "(GMT)" not in here.text


async def test_goes_to_another_collection(server, managed, form):
    async with form() as here:
        await here.press("m")
        await here.settle()
        await here.point("OptionList", "Drafts")
        await here.press("enter")
        assert here.sections["collection"] == "collection-2"


async def test_who_sees_the_values(server, form):
    settings = {"metadataSecurityDefault": [], "metadataCustomSecurity": {"dc.subject": [0, 1]}}
    server.replies["/server/api/core/securitysettings/none"] = (200, settings)
    async with form() as here:
        await here.point("#form", "Subject")
        assert "Who sees it" not in here.text
        await here.press("enter")
        await here.type("Water")
        await here.press("ctrl+s")
        [value] = here.sections["describe"]["dc.subject"]
        assert (value["value"], value["securityLevel"]) == ("Water", 1)
        await here.press("v")
        await here.point("OptionList", "Everyone")
        await here.press("enter")
        [value] = here.sections["describe"]["dc.subject"]
        assert (value["value"], value["securityLevel"]) == ("Water", 0)


@pytest.fixture
def item_form(server, terminal, managed):
    """Opens the form of an item that is in the repository."""
    from contextlib import asynccontextmanager

    server.depositing.modes = ["FULL"]
    server.depositing.kind = "Person"
    submission = server.depositing.add("item-25:FULL", "edititem", dc_title="On light")

    @asynccontextmanager
    async def opened():
        async with terminal(server.url, size=(150, 50)) as here:
            await log_in(here)
            await here.press("enter", "e")
            await here.point("OptionList", "Edit it with the form")
            await here.press("enter")
            here.sections = submission["sections"]
            yield here

    return opened


async def test_edits_an_item_that_is_in_the_repository(server, item_form):
    async with item_form() as here:
        assert "In the repository. What you" in here.text
        assert "Send" not in here.text and "Move" not in here.text
        await here.press("ctrl+s", "m")
        await here.point("#form", "Title")
        await here.press("enter")
        await here.type("s")
        await here.press("enter")
        assert saved(here, "dc.title") == ["On lights"]
        server.requests.clear()
        await here.press("escape")
        assert any(path.startswith("/server/api/core/items/item-25?") for path in server.requests)


async def test_one_of_several_forms(server, terminal, managed):
    server.depositing.modes = ["FULL", "OWNER"]
    server.depositing.add("item-25:OWNER", "edititem", dc_title="On light")
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("enter", "e")
        await here.point("OptionList", "Edit it with the form")
        await here.press("enter")
        await here.point("OptionList", "Owner")
        await here.press("enter")
        assert "In the repository" in here.text


async def test_keeps_the_values_that_the_form_has_no_room_for(server, item_form):
    async with item_form() as here:
        here.sections["describe"]["dc.title"] = [
            value("Light") | {"language": "en"},
            value("Luz") | {"language": "pt_BR"},
        ]
        here.sections["describe"]["dc.subject"] = [
            value("sun") | {"language": "en"},
            value("sol") | {"language": "pt_BR"},
        ]
        await here.press("r")
        await here.point("#form", "Title")
        await here.press("enter")
        assert "The other values stay as they are" in here.text
        await here.type("s")
        await here.press("enter")
        assert saved(here, "dc.title") == ["Lights", "Luz"]
        await here.point("#form", "Subject")
        await here.press("enter")
        here.app.screen.query_one("TextArea").text = "sun\nsóis"
        await here.press("ctrl+s")
        found = here.sections["describe"]["dc.subject"]
        assert [(one["value"], one["language"]) for one in found] == [("sun", "en"), ("sóis", "pt_BR")]


async def test_the_address_of_the_page(server, item_form):
    server.depositing.steps.append(("page", "custom-url", None, None))
    async with item_form() as here:

        async def write(last: str) -> None:
            here.app.screen.query_one("#last").value = last
            await here.press("ctrl+s")

        await here.point("#form", "Last part of the address")
        await here.press("enter")
        await write("jane doe")
        # Only what is wrong now, and not what was missing before
        assert "It can only have letters, digits, - and _" in here.text
        await write("jane-doe")
        assert here.sections["page"] == {"url": "jane-doe"}
        assert "https://repository.example.org" in here.text
        await here.press("enter")
        await write("jane")
        assert here.sections["page"] == {"url": "jane", "redirected-urls": ["jane-doe"]}
        await here.point("#form", "An old one")
        await here.press("delete")
        assert here.sections["page"] == {"url": "jane", "redirected-urls": []}
        await here.point("#form", "Last part of the address")
        await here.press("enter")
        await write("")
        assert "page" not in here.sections


async def test_what_the_publisher_allows(server, form):
    server.depositing.steps.append(("policy", "opfPolicy", None, None))
    version = {
        "articleVersion": "accepted",
        "embargo": {"amount": 12, "units": "months"},
        "locations": ["Any [b]site", "Home page"],
        "licenses": ["CC BY"],
        "conditions": None,
    }
    policies = [
        {"permittedVersions": [version], "urls": {"https://example.org/rules": "Rules"}},
        {"openAccessProhibited": True},
    ]
    journal = {"titles": ["Tides"], "publisher": {"name": "Test Press"}, "policies": policies}
    async with form() as here:
        assert "It needs the ISSN" in here.text
        here.sections["policy"] = {
            "retrievalTime": "2030-01-31T00:00:00Z",
            "opfResponse": {"error": False, "journals": [journal]},
        }
        await here.press("r")
        assert "After 12 months · Any [b]site and 1 more" in here.text
        assert "The publisher doesn't allow it" in here.text and "Last time on 2030-01-31" in here.text
        await here.point("#form", "Accepted version")
        assert "CC BY" in here.text and "Rules: https://example.org/rules" in here.text
        await here.point("#form", "Ask again")
        await here.press("enter")
        assert "retrievalTime" not in here.sections["policy"]
        here.sections["policy"] = {"sherpaResponse": {"error": True, "message": "No results found"}}
        await here.press("r")
        assert "No answer" in here.text
