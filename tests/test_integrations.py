import pytest
from conftest import an_item
from conftest import asked
from conftest import log_in
from test_admin import fill_in
from test_admin import open_section
from test_system import manage_collection
from test_system import pick

from dspace_tui import orcid
from dspace_tui.connection import ServerProblem


async def open_item(here) -> None:
    await log_in(here)
    await here.press("enter")


# Quality assurance


async def test_lists_what_could_be_better(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_section(here, "Quality assurance")
        for text in (
            "Missing abstracts",
            "More identifiers",
            "Requests to withdraw an item",
            "OpenAIRE",
            "People",
        ):
            assert text in here.text
        await here.press("f")
        await here.type("people")
        await here.pilot.pause(0.4)
        await here.settle()
        assert "Missing abstracts" not in here.text


async def test_the_section_needs_a_server_that_has_it(server, terminal, integrating):
    server.may -= {"canSeeQA", "coarNotifyEnabled"}
    async with terminal(server.url) as here:
        await open_section(here, "Health")
        assert "Quality assurance" not in here.text
        assert "Notify" not in here.text


async def test_accepts_an_abstract(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_section(here, "Quality assurance")
        await here.point("#records", "Missing abstracts")
        await here.press("enter")
        for text in ("Item number 25", "[red]Corals grew slower.", "How sure it is: 90%"):
            assert text in here.text
        await here.press("enter")
        await pick(here, "Add this abstract")
        assert integrating.decisions == {"abstract": "ACCEPTED"}
        assert "Nothing waits for a decision here." in here.text


@pytest.mark.parametrize(("option", "decision"), [("Reject it", "REJECTED"), ("Ignore it", "DISCARDED")])
async def test_does_not_accept_an_identifier(server, terminal, integrating, option, decision):
    async with terminal(server.url) as here:
        await open_section(here, "Quality assurance")
        await here.point("#records", "More identifiers")
        await here.press("enter")
        assert "doi 10.1000/1" in here.text
        await here.press("enter")
        await pick(here, option)
        assert integrating.decisions == {"doi": decision}


async def test_links_a_project_that_is_there(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_section(here, "Quality assurance")
        await here.point("#records", "Missing projects")
        await here.press("enter", "enter")
        assert "Create the project, and link the item to it" in here.text
        await pick(here, "Choose a project")
        await here.press("enter", "enter")
        assert asked(server, "search/objects")[-1]["configuration"] == ["project"]
        assert "project" in integrating.projects
        assert "Link the item to Doe, Jane" in here.text
        # Another one takes its place
        await pick(here, "Choose another project")
        await here.press("enter", "enter")
        await pick(here, "Link the item to")
        assert integrating.decisions == {"project": "ACCEPTED"}


async def test_asks_before_it_withdraws_an_item(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_section(here, "Quality assurance")
        await here.point("#records", "Requests to withdraw")
        await here.press("enter", "enter")
        await pick(here, "Withdraw the item")
        assert "Nobody but administrators sees it" in here.text
        await here.press("enter")
        assert integrating.decisions == {}
        await here.press("enter")
        await pick(here, "Withdraw the item")
        await pick(here, "Withdraw it")
        assert integrating.decisions == {"wrong": "ACCEPTED"}


async def test_what_waits_about_one_item(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_item(here)
        await here.press("e")
        await pick(here, "What waits for a decision")
        for text in ("Waiting for a decision: Item number 25", "Missing abstracts", "Missing projects", "Reef watch"):
            assert text in here.text
        await here.point("#form", "10.1000/1")
        await here.press("enter")
        await pick(here, "Add this identifier")
        assert integrating.decisions == {"doi": "ACCEPTED"}


async def test_a_reader_asks_to_withdraw_an_item(server, terminal, integrating, managed):
    managed.may, server.may = set(), {"canSeeQA"}
    integrating.events.clear()
    integrating.asks = ["request-withdrawn", "something-new"]
    async with terminal(server.url) as here:
        await open_item(here)
        await here.press("e")
        await pick(here, "Ask to withdraw it")
        await here.press("ctrl+s")
        assert "Write something first." in here.text
        await here.type("Wrong file")
        await here.press("ctrl+s")
        assert integrating.events["asked"]["message"] == {"reason": "Wrong file"}
        assert "waits for the managers" in here.notices[-1]
        await here.press("e")
        assert "Ask to withdraw it" not in here.text
        await pick(here, "What waits for a decision")
        await here.press("enter")
        # They can't decide about it
        assert "Reject it" not in here.text
        await pick(here, "Take the request back")
        assert integrating.events == {}


# Suggestions


async def test_starts_a_submission_from_a_suggestion(server, terminal, integrating):
    server.depositing.add(100, dc_title="Light in the sea")
    async with terminal(server.url) as here:
        await open_section(here, "Suggested publications")
        assert "Doe, Jane" in here.text
        await here.press("enter")
        for text in ("Publications of Doe, Jane, from OpenAIRE", "99% · 2020 · Doe, Jane", "The name matches"):
            assert text in here.text
        await here.press("enter")
        await pick(here, "Start a submission")
        await here.press("enter", "enter")
        assert integrating.taken == ["1 to collection-1"]
        assert "Submission" in here.text


async def test_a_publication_of_someone_else(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_section(here, "Suggested publications")
        await here.press("enter", "enter")
        await pick(here, "It is not theirs")
        assert list(integrating.suggestions) == ["openaire:person-1:2"]
        assert "Light in the sea" not in here.text


# COAR Notify


async def test_adds_a_service(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_section(here, "Notify services")
        assert "Peer reviews · review" in here.text
        await here.press("a")
        await fill_in(here, name="Other", ldnUrl="https://reviews.example.org/inbox", lowerIp="192.0.2")
        assert "Write the IP addresses as" in here.text
        await fill_in(here, lowerIp="192.0.2.9", upperIp="192.0.2.1")
        assert "after the last one" in here.text
        await fill_in(here, upperIp="", score="2")
        assert "a number from 0 to 1" in here.text
        await fill_in(here, score="0,25")
        assert "There is a service with this inbox already." in here.text
        await fill_in(here, ldnUrl="https://other.example.org/inbox")
        new = integrating.services[2]
        assert (new["lowerIp"], new["upperIp"], new["score"], new["enabled"]) == ("192.0.2.9", "192.0.2.9", 0.25, True)
        # What it can be asked for comes next
        await here.point("#form", "Endorsement")
        await here.press("enter")
        await fill_in(here, when="always", filter="type-equals-dataset_condition")
        pattern = {"pattern": "request-endorsement", "constraint": "type-equals-dataset_condition", "automatic": True}
        assert new["notifyServiceInboundPatterns"] == [pattern]
        assert "For every new item, without anybody asking, if it passes the filter" in here.text


async def test_changes_a_service(server, terminal, integrating):
    service = integrating.services[1]
    async with terminal(server.url) as here:
        await open_section(here, "Notify services")
        await here.press("enter")
        assert "192.0.2.1 to 192.0.2.9" in here.text
        await here.press("enter")
        await fill_in(here, description="", enabled=False)
        assert (service["description"], service["enabled"], service["name"]) == (None, False, "Open Reviews")
        await here.point("#form", "Review ")
        await here.press("enter")
        await fill_in(here, when="no")
        assert service["notifyServiceInboundPatterns"] == []
        await here.press("escape")
        assert "off" in here.text
        await here.press("delete")
        await pick(here, "Delete it")
        assert integrating.services == {}


async def test_sends_a_message_again(server, terminal, integrating):
    async with terminal(server.url) as here:
        await open_section(here, "Notify messages")
        for text in ("Offer, review", "to Open Reviews · Item number 25", "failed", "Accept, review", "from Open"):
            assert text in here.text
        await here.point("#records", "Offer")
        await here.press("enter")
        await here.point("#form", "Message")
        await here.press("enter")
        assert '"Offer"' in here.text
        await here.press("escape", "a")
        assert integrating.messages["offer"]["queueStatusLabel"] == "QUEUE_STATUS_QUEUED_FOR_RETRY"
        assert "Waiting" in here.text


async def test_an_item_shows_what_was_asked_about_it(server, terminal, integrating):
    integrating.requests = [{"serviceName": "[red]Reviews", "offerType": "Review", "status": "ACCEPTED"}]
    async with terminal(server.url) as here:
        await here.press("enter")
        # Only for who is logged in
        assert "[red]Reviews" not in here.text
        await log_in(here)
        assert "Review: [red]Reviews, accepted" in here.text


async def test_asks_for_a_review_in_a_submission(server, terminal, integrating):
    server.depositing.steps.append(("notify", "coarnotify", None, None))
    sections = server.depositing.add(1, dc_title="On light")["sections"]
    integrating.a_service(2, "Club", [{"pattern": "request-review", "constraint": "", "automatic": False}])
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("4", "enter")
        # Nobody does the other thing that can be asked
        assert "Copy to it" not in here.text
        for name in ("Open Reviews", "Club"):
            await here.point("#form", "Review ")
            await here.press("enter")
            await pick(here, name)
        assert sections["notify"] == {"request-review": [1, 2]}
        assert "Open Reviews, Club" in here.text
        await here.point("#form", "Review ")
        await here.press("enter")
        await pick(here, "✓ Open Reviews")
        assert sections["notify"] == {"request-review": [2]}


# Harvesting and DOIs


async def test_copies_items_from_another_repository(server, terminal, integrating, running):
    async with terminal(server.url) as here:
        await manage_collection(here, "Copy items from another")
        assert "No other repository" in here.text
        await here.press("enter")
        await fill_in(here, source="example.org/oai", set="wrong", format="qdc")
        assert "Write the whole address" in here.text
        await fill_in(here, source="https://example.org/oai")
        assert "There is no answer at this address" in here.text
        await fill_in(here, set="")
        wanted = {"oai_source": "https://example.org/oai", "oai_set_id": "all", "metadata_config_id": "qdc"}
        assert wanted.items() <= integrating.harvest.items()
        for text in ("All of it", "Qualified Dublin Core", "Only the metadata", "Ready", "Never"):
            assert text in here.text

        await here.press("n")
        await pick(here, "Copy what is new")
        assert "The script has completed" in here.text
        assert '"-r"' in running.sent[-1] and "collection-1" in running.sent[-1]
        await here.press("escape", "n")
        await pick(here, "Delete the items here")
        assert "changed in them here is lost" in here.text
        await pick(here, "Delete them and copy again")
        assert '"-o"' in running.sent[-1]

        await here.press("escape", "delete")
        await pick(here, "Stop")
        assert integrating.harvest["harvest_type"] == "NONE"
        assert "No other repository" in here.text


async def test_gives_an_item_a_doi(server, terminal, integrating, managed):
    managed.may |= {"canRegisterDOI"}
    async with terminal(server.url) as here:
        await open_item(here)
        await here.press("e")
        await pick(here, "Give it a DOI")
        assert "10.5072/1 (to be registered)" in here.text
        await here.press("e")
        assert "Give it a DOI" not in here.text


# Profiles and ORCID


async def open_profile(here) -> None:
    await log_in(here)
    await here.press("l")
    await pick(here, "Your researcher profile")


async def test_creates_a_profile(server, terminal, integrating, managed):
    async with terminal(server.url) as here:
        await open_profile(here)
        assert "You have none yet" in here.text
        await here.press("enter")
        await pick(here, "Create a new one")
        assert integrating.profile
        for text in ("Doe, Jane", "Only you and administrators", "OpenAIRE"):
            assert text in here.text
        # This server has no ORCID
        assert "ORCID" not in here.text
        await here.point("#form", "Who sees it")
        await here.press("enter")
        assert integrating.profile["visible"]
        await here.point("#form", "OpenAIRE")
        await here.press("enter")
        assert "Light in the sea" in here.text
        await here.press("escape")
        await here.point("#form", "Name")
        await here.press("delete")
        await pick(here, "Delete it")
        assert integrating.profile is None


async def test_an_item_about_the_person_becomes_the_profile(server, terminal, integrating, managed):
    managed.may |= {"canClaimItem"}
    # The simulated search looks for the query in the title
    server.items.append(an_item(31, dc_title=['person.email:"jane@example.org"']))
    async with terminal(server.url) as here:
        await open_profile(here)
        await here.press("enter")
        await pick(here, "Use the one that describes")
        assert integrating.claimed == ["item-31"]


async def test_servers_without_profiles(server, terminal, integrating):
    integrating.has_profiles = False
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("l")
        assert "Log out here" in here.text
        assert "researcher profile" not in here.text


@pytest.fixture
def connected(integrating, managed):
    """A profile that is connected with ORCID, with two things that wait to go there."""
    managed.may |= {"canSynchronizeWithORCID"}
    chosen = {"mode": "MANUAL", "publicationsPreference": "DISABLED", "fundingsPreference": "DISABLED"}
    chosen |= {"profilePreferences": ["BIOGRAPHICAL"]}
    integrating.profile = {
        "id": "jane",
        "visible": True,
        "orcid": "0000-0002-1825-0097",
        "orcidSynchronization": chosen,
    }
    for number, word in enumerate(("[red]Reefs", "Light"), 1):
        integrating.queue[number] = {"id": number, "description": word, "recordType": "KEYWORDS", "operation": "INSERT"}
    return integrating


@pytest.fixture
def unconnected(connected, monkeypatch):
    """A profile to connect, and what the window of the browser answers, by the address where it opens."""
    connected.profile |= {"orcid": None, "orcidSynchronization": None}
    connected.opened = []
    connected.comes_back = "?code=0000-0002-1825-0097"

    def window(address, back, given_up):
        connected.opened.append(address)
        if isinstance(connected.comes_back, Exception):
            raise connected.comes_back
        while not connected.comes_back and not given_up.wait(0.01):
            pass
        return orcid.answer_in(f"{back}{connected.comes_back}")

    monkeypatch.setattr("dspace_tui.orcid.wait_for_answer", window)
    return connected


async def open_orcid(here) -> None:
    await open_profile(here)
    await here.point("#form", "Your ORCID iD")
    await here.press("enter")


async def test_connects_with_orcid(server, terminal, unconnected):
    async with terminal(server.url) as here:
        await open_orcid(here)
        [address] = unconnected.opened
        assert address.startswith("https://orcid.example.org/authorize?client_id=APP-1&response_type=code&")
        assert "scope=%2Fauthenticate+%2Fread-limited" in address
        # Where the site of the repository is, as ORCID knows it. Nothing has to be there
        assert address.endswith(
            "redirect_uri=https%3A%2F%2Frepository.example.org%2Fentities%2Fperson%2Fperson-1%2Forcid"
        )
        assert here.notices == ["Now choose what goes to ORCID."]
        assert "0000-0002-1825-0097" in here.text and "Only when you send it" in here.text


async def test_does_not_agree_at_orcid(server, terminal, unconnected):
    unconnected.comes_back = "?error=access_denied"
    async with terminal(server.url) as here:
        await open_orcid(here)
        assert "You didn't agree on the site of ORCID, so nothing changed." in here.text
        await here.press("escape")
        assert "Not connected" in here.text


async def test_gives_up_connecting(server, terminal, unconnected):
    unconnected.comes_back = ""
    async with terminal(server.url) as here:
        await open_profile(here)
        await here.point("#form", "Your ORCID iD")
        await here.pilot.press("enter")
        await here.pilot.pause(0.2)
        assert "Log in and agree in the window that opens." in here.text
        await here.press("escape")
        assert "Not connected" in here.text


async def test_the_window_needs_another_part(server, terminal, unconnected):
    unconnected.comes_back = ImportError("No module named 'playwright'")
    async with terminal(server.url) as here:
        await open_orcid(here)
        assert "dspace-tui[browser]" in here.text


def test_what_orcid_says_is_wrong():
    with pytest.raises(ServerProblem, match="ORCID refused it: Bad scope"):
        orcid.answer_in("https://example.org/?error=invalid_scope&error_description=Bad+scope")
    with pytest.raises(ServerProblem, match="it gave no code"):
        orcid.answer_in("https://example.org/")


async def test_chooses_what_goes_to_orcid(server, terminal, connected):
    async with terminal(server.url) as here:
        await open_profile(here)
        for text in ("0000-0002-1825-0097", "Names, country and keywords", "Waiting to go to ORCID (2)"):
            assert text in here.text
        await here.point("#form", "Publications  ")
        await here.press("enter")
        await fill_in(here, mode="BATCH", publications=True, biographical=False, identifiers=True)
        assert connected.profile["orcidSynchronization"] == {
            **{"mode": "BATCH", "publicationsPreference": "ALL", "fundingsPreference": "DISABLED"},
            "profilePreferences": ["IDENTIFIERS"],
        }
        await here.point("#form", "Your ORCID iD")
        await here.press("delete")
        await pick(here, "Disconnect")
        assert connected.profile["orcid"] is None
        assert "Not connected" in here.text


async def test_sends_to_orcid(server, terminal, connected):
    connected.disconnection = "only_admin"
    connected.orcid_says = (409, "It is there already")
    async with terminal(server.url) as here:
        await open_profile(here)
        await here.point("#form", "Your ORCID iD")
        await here.press("delete")
        assert "Disconnect from ORCID" not in here.text
        await here.point("#form", "[red]Reefs")
        await here.press("enter")
        assert here.notices[-1] == "ORCID refused it: It is there already"
        connected.orcid_says = (201, "")
        await here.press("enter")
        assert list(connected.queue) == [2]
        await here.press("delete")
        assert connected.queue == {}
        assert "Nothing" in here.text
