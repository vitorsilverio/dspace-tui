import json

import pytest
from conftest import log_in
from test_admin import fill_in
from test_admin import open_section
from test_motion import until

from dspace_tui import processes
from dspace_tui.dialogs import FileChooser

WHO = ("jane@example.org", "secret")


async def pick(here, option: str) -> None:
    """Choose something in the window that is open."""
    await here.point("OptionList", option)
    await here.press("enter")


async def manage(here, option: str) -> None:
    await here.press("e")
    await pick(here, option)


async def manage_collection(here, action: str) -> None:
    await log_in(here)
    await here.press("3", "enter", "down")
    await here.press("e")
    await pick(here, action)


# Processes


async def test_lists_the_processes(server, terminal, running):
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        for text in ("curate #2", "failed", "metadata-export #1", "done", "1 min 5 s", "-i collection-1"):
            assert text in here.text
        await here.press("f")
        await here.type("failed")
        await here.pilot.pause(0.4)
        await here.settle()
        assert "metadata-export #1" not in here.text


async def test_who_is_no_administrator_sees_their_own(server, terminal, running):
    running.sees_all = False
    server.may = {"canManageGroups"}
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        assert "curate #2" in here.text
        assert "metadata-export #1" not in here.text
        assert "Health" not in here.text


async def test_opens_a_process_and_downloads_its_file(server, terminal, running, tmp_path, monkeypatch):
    monkeypatch.setattr("dspace_tui.item.user_downloads_path", lambda: tmp_path)
    server.replies["/server/api/core/bitstreams/made/content"] = (200, b"id,title")
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        await here.point("#records", "metadata-export")
        await here.press("enter")
        for text in ("Jane Doe", "1 min 5 s", "[red]export.csv", "12:06:07  [red]One line is strange"):
            assert text in here.text
        # The cursor is on the file already
        await here.press("enter")
        await here.settle()
    assert next(tmp_path.glob("*export.csv")).read_bytes() == b"id,title"


async def test_follows_a_process_until_it_ends(server, terminal, running, monkeypatch):
    monkeypatch.setattr(processes, "PAUSE", 0.05)
    running.a_process("curate", [], "RUNNING")
    async with terminal(server.url, settled=False) as here:
        await until(here, lambda: "Recent submissions" in here.text)
        await here.app.log_in(lambda client: client.login(*WHO))
        await here.pilot.press("5")
        sections = here.app.screen.query_one("#sections")
        sections.highlighted = [section.name for section in here.app.screen.sections].index("Processes")
        await until(here, lambda: "curate #3" in here.text)
        here.app.screen.query_one("#records").focus()
        await here.pilot.press("enter")
        await until(here, lambda: "Running for" in here.text)
        # The server keeps the ones that run
        await here.pilot.press("delete")
        running.processes[3] |= {"processStatus": "COMPLETED", "endTime": "2026-12-26T12:06:09.748+00:00"}
        await until(here, lambda: "Took" in here.text and "2 s" in here.text)
        assert 3 in running.processes


async def test_what_it_wrote_can_come_after_the_end(server, terminal, running, monkeypatch):
    monkeypatch.setattr(processes, "PAUSE", 0.05)
    running.late = 1
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        await here.press("enter")
        assert "The script has completed" in here.text


async def test_says_how_a_process_ended_when_nobody_looks(server, terminal, running, monkeypatch):
    monkeypatch.setattr(processes, "PAUSE", 0.05)
    running.state = "RUNNING"
    async with terminal(server.url, settled=False) as here:
        await until(here, lambda: "Recent submissions" in here.text)
        await here.app.log_in(lambda client: client.login(*WHO))
        process = await here.app.client.run_script("curate")
        await here.app.push_screen(processes.ProcessScreen(process, "home"))
        await until(here, lambda: "Running for" in here.text)
        await here.pilot.press("escape")
        running.processes[3]["processStatus"] = "FAILED"
        await until(here, lambda: "curate #3: failed" in here.notices)


async def test_deletes_a_process(server, terminal, running):
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        await here.press("delete")
        assert "deleted with it" in here.text
        await pick(here, "Delete it")
        assert 2 not in running.processes
        assert "curate #2" not in here.text


async def test_runs_a_script_with_a_file(server, terminal, running, tmp_path):
    table = tmp_path / "items.csv"
    table.write_text("id,dc.title\n")
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        await here.press("a")
        await here.type("metadata-imp")
        await here.pilot.pause(0.4)
        await here.settle()
        await here.press("enter", "enter")
        # What is mandatory comes first
        assert here.app.focused.id == "p_f"
        await here.press("ctrl+s")
        assert "Source file is missing" in here.text
        await fill_in(here, p_f="/no/such/file")
        assert "There is no such file" in here.text
        await here.press("ctrl+o")
        assert isinstance(here.app.screen, FileChooser)
        await here.type(str(table))
        await here.press("enter")
        await fill_in(here, p_v=True)
        assert "metadata-import #3" in here.text
    assert '[{"name": "-v"}, {"name": "-f", "value": "items.csv"}]' in running.sent[0]
    assert "id,dc.title" in running.sent[0]


async def test_a_refused_script_says_so(server, terminal, running):
    running.refuses = True
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        await here.press("a")
        await here.type("curate")
        await here.pilot.pause(0.4)
        await here.settle()
        await here.press("enter", "enter")
        await fill_in(here, p_t="nothing")
        assert "The script refuses this" in here.text


async def test_asks_before_a_script_that_deletes(server, terminal, running):
    async with terminal(server.url) as here:
        await open_section(here, "Processes")
        await here.press("a")
        await here.type("object-del")
        await here.pilot.pause(0.4)
        await here.settle()
        await here.press("enter", "enter")
        here.app.screen.query_one("#p_i").value = "123456789/1"
        await here.pilot.press("ctrl+s")
        await until(here, lambda: "is deleted for good" in here.text)
        await here.pilot.press("enter")
        await here.settle()
        assert running.sent == []
        await here.pilot.press("ctrl+s")
        await until(here, lambda: "is deleted for good" in here.text)
        await here.pilot.press("up", "enter")
        await here.settle()
        assert "object-deletion #3" in here.text


# What a script does with a collection or an item


async def test_exports_the_metadata_of_a_collection(server, terminal, running):
    async with terminal(server.url) as here:
        await manage_collection(here, "Export the metadata")
        await pick(here, "All of it")
        assert "metadata-export #3" in here.text
    assert '[{"name": "-i", "value": "collection-1"}, {"name": "-a"}]' in running.sent[0]


async def test_exports_what_a_search_found(server, terminal, running):
    server.items[0]["name"] = "Water, a, b"
    async with terminal(server.url) as here:
        await here.press("2", "escape")
        assert "Manage" not in here.text
        await log_in(here)
        await here.press("2")
        here.app.screen.query_one("#query").value = "water"
        await here.press("r", "f")
        here.app.screen.query_one("Input").value = "a, b"
        await here.press("ctrl+s")
        await manage(here, "Export all that was found")
        assert "Export what was found" in here.text
        await here.press("enter")
        assert "metadata-export-search" in here.text
    [sent] = running.sent
    assert '{"name": "-q", "value": "water"}' in sent
    assert "=a, b" in sent


async def test_exports_the_items(server, terminal, running):
    async with terminal(server.url) as here:
        await manage_collection(here, "Export it with")
        await fill_in(here, files=False)
        assert "export #3" in here.text
    told = {one["name"]: one.get("value") for one in running.processes[3]["parameters"]}
    assert told == {"-t": "COLLECTION", "-i": "collection-1", "-n": "1", "-x": None}


async def test_imports_items(server, terminal, running, tmp_path):
    archive = tmp_path / "items.zip"
    archive.write_bytes(b"PK")
    async with terminal(server.url) as here:
        await manage_collection(here, "Import items")
        await fill_in(here, file=str(archive))
        assert "import #3" in here.text
    told = {one["name"]: one.get("value") for one in running.processes[3]["parameters"]}
    # It only checks, unless the person says otherwise
    assert told == {"-a": None, "-c": "collection-1", "-v": None, "-z": "items.zip"}


async def test_curates_an_item(server, terminal, running):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("enter", "e")
        assert "Import items" not in here.text
        await pick(here, "Run a curation")
        assert "Do nothing, only to test" in here.text
        await pick(here, "My task")
        assert "curate #3" in here.text
    assert running.processes[3]["parameters"][0]["value"] == "my_task"
    assert running.processes[3]["parameters"][1]["value"].startswith("123456789/")


async def test_changes_the_access(server, terminal, running):
    async with terminal(server.url) as here:
        await manage_collection(here, "Change who can open")
        await fill_in(here, who="embargo")
        assert "Write the date as" in here.text
        await fill_in(here, date="2030-01-31")
        assert "bulk-access-control #3" in here.text
    rules = json.loads(
        running.sent[0].partition('{"bitstream"')[1] + running.sent[0].partition('{"bitstream"')[2].splitlines()[0]
    )
    conditions = [{"name": "embargo", "startDate": "2030-01-31"}]
    assert rules == {"bitstream": {"mode": "replace", "accessConditions": conditions}}


async def test_changes_the_access_of_the_marked_items(server, terminal, running):
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("2", "escape", "space", "space")
        assert "2 marked" in here.text
        await manage(here, "Who can open the files of the 2 marked")
        assert "Access to 2 items" in here.text
        await here.press("ctrl+s")
        assert "bulk-access-control" in here.text
        await here.press("escape")
        assert "2 marked" in here.text
        await here.press("x")
        assert "marked" not in here.text
    [sent] = running.sent
    assert sent.count('"name": "-u"') == 2


async def test_the_menu_only_has_what_the_person_can_run(server, terminal, running, managed):
    managed.may -= {"administratorOf"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("enter", "e")
        assert "Edit the metadata" in here.text
        assert "Run a curation" not in here.text


# The state of the server


async def test_the_health_starts_with_what_is_wrong(server, terminal, running):
    async with terminal(server.url) as here:
        await open_section(here, "Health")
        text = here.text
        assert text.index("The whole server") < text.index("Index of the search") < text.index("Search engines")
        assert text.index("Search engines") < text.index("Database")
        assert "No answer from [red]Solr" in text
        assert "PostgreSQL" not in text
        await here.press("enter")
        assert "Java version" in here.text
        await here.press("escape")
        await here.point("#records", "Database")
        await here.press("enter")
        assert "PostgreSQL" in here.text


async def test_shows_an_alert_to_everyone(server, terminal, running):
    async with terminal(server.url) as here:
        await open_section(here, "Alert for everyone")
        await here.press("a")
        await fill_in(here, message="Closed on [red]Sunday", until="tomorrow")
        assert "Write the time as" in here.text
        await fill_in(here, until="2999-01-31 18:00")
        assert "Closed on [red]Sunday" in here.text
        assert "counts down to 2999-01-31 18:00" in here.text
        await here.press("1", "r")
        assert "⚠ Closed on [red]Sunday" in here.text
        # There is only one, so a new one changes it
        await here.press("5", "a")
        assert here.app.screen.query_one("#message").value == "Closed on [red]Sunday"
        await fill_in(here, active=False)
        await here.press("1", "r")
        assert "⚠" not in here.text
    assert running.alerts[0]["message"] == "Closed on [red]Sunday"


async def test_the_audit_has_names(server, terminal, running):
    event = {"id": "event-1", "eventType": "MODIFY_METADATA", "timeStamp": "2026-12-26T12:09:31.168+00:00"}
    event |= {"epersonUUID": "jane", "subjectUUID": "gone", "subjectType": "ITEM", "action": "REMOVE"}
    running.events = [{**event, "metadataField": "dc_subject", "value": "[red]Floods", "type": "auditevent"}]
    async with terminal(server.url) as here:
        await open_section(here, "Audit")
        assert "Modify metadata: something that is gone" in here.text
        assert "Jane Doe · remove dc.subject: [red]Floods" in here.text
        await here.press("enter")
        assert "gone" in here.text
        assert "By" in here.text


async def test_a_report_leads_to_the_items(server, terminal, running):
    running.items = [server.items[24]]
    async with terminal(server.url) as here:
        await open_section(here, "Reports")
        await here.point("#records", "Items without files")
        await here.press("enter")
        assert "1 in 1 collection" in here.text
        assert "1 of 5" in here.text
        await here.press("enter")
        await here.press("enter")
        assert "Files" in here.text
    assert "filters=has_no_originals" in next(one for one in server.requests if "filteredcollections" in one)


async def test_leaves_out_what_the_server_does_not_have(server, terminal, running):
    running.settings["audit.enabled"] = ["false"]
    del running.settings["contentreport.enable"]
    async with terminal(server.url) as here:
        await open_section(here, "People")
        assert "Health" in here.text
        assert "Audit" not in here.text
        assert "Reports" not in here.text


# Statistics


def a_report(uuid: str, kind: str, **views: int) -> dict:
    points = [{"id": name, "label": name.replace("_", " "), "values": {"views": n}} for name, n in views.items()]
    return {"id": f"{uuid}_{kind}", "report-type": kind, "type": "usagereport", "points": points}


async def test_statistics_of_an_item(server, terminal, running):
    running.reports["item-25"] = [
        a_report("item-25", "TotalVisitsPerMonth", November_2026=3, December_2026=1234),
        a_report("item-25", "TotalVisits", An_item=1237),
        a_report("item-25", "TotalDownloads"),
        a_report("item-25", "TopCountries", Brazil=30, Portugal=7),
    ]
    async with terminal(server.url) as here:
        await here.press("enter", "t")
        for text in ("Dec 26", "1,234", "1,237", "Brazil", "37 in all", "Nothing here yet"):
            assert text in here.text
        assert "Cities" not in here.text
        await here.press("escape")
        assert "Files" in here.text


async def test_statistics_of_the_repository(server, terminal, running, managed):
    running.reports["site-1"] = [a_report("site-1", "TotalVisits", First=5, Second=2)]
    running.reports["site-1"][0]["points"].append({"id": "3", "label": "First", "values": {"views": 1}})
    async with terminal(server.url) as here:
        assert "Statistics" not in here.text
        managed.may |= {"canViewUsageStatistics"}
        await here.press("r", "t")
        assert "The most visited items of Test repository" in here.text
        assert "in all" not in here.text
        # The meters are right even when two items have the same title
        assert list(here.app.screen.query_one("#TotalVisits").parts.values()) == [1, 0.4, 0.2]


@pytest.mark.parametrize(
    ("seconds", "text"), [(0.4, "less than a second"), (42, "42 s"), (125, "2 min 5 s"), (7300, "2 h 1 min")]
)
def test_how_long_a_process_took(seconds, text):
    from datetime import UTC
    from datetime import datetime
    from datetime import timedelta

    from dspace.dspace_objects import Process

    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = start + timedelta(seconds=seconds)
    process = Process(processId=1, scriptName="x", processStatus="COMPLETED", startTime=start, endTime=end)
    assert processes.took(process) == text


async def test_the_end_of_a_long_log_stays_on_the_screen(server, terminal, running, monkeypatch):
    monkeypatch.setattr(processes, "PAUSE", 0.05)
    running.a_process("curate", [], "RUNNING")
    running.before = "A line that is long enough to need two lines or more when there is a scrollbar beside it\n" * 60
    async with terminal(server.url, size=(120, 30)) as here:
        await here.app.log_in(lambda client: client.login(*WHO))
        process = await here.app.client.get_process(3)
        await here.app.push_screen(processes.ProcessScreen(process, "home"))
        await until(here, lambda: "The script has completed" in here.text)
        # Who reads something above stays there
        here.app.screen.query_one("#log").focus()
        await here.pilot.press("home")
        await until(here, lambda: "The script has completed" not in here.text)
        running.before += "One more\n" * 20
        await here.pilot.pause(0.3)
        assert "The script has completed" not in here.text
        await here.pilot.press("end")
        await until(here, lambda: "The script has completed" in here.text)
        running.processes[3]["processStatus"] = "COMPLETED"
        await until(here, lambda: "Took" in here.text)
