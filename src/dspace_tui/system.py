"""How the server is: its processes, its parts, the alert for everyone, the log of what was done and the reports."""

from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceObject
from dspace.dspace_objects import AlertSessions
from dspace.dspace_objects import AuditEvent
from dspace.dspace_objects import CollectionReportLine
from dspace.dspace_objects import Health
from dspace.dspace_objects import Process
from dspace.dspace_objects import ReportFilter
from dspace.dspace_objects import SystemWideAlert
from textual.content import Content

from dspace_tui import objects
from dspace_tui import processes
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Form
from dspace_tui.manage import ManageScreen
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.session import Session
from dspace_tui.widgets import ServerScreen

# How many of the newest processes a word is looked for in, because the server can't search them
SEARCHED = 500


class Processes(Section):
    """The scripts that run on the server, and the ones that ran."""

    name = "Processes"
    group = "system"
    one = "process"
    hint = "Type a script or a state, such as failed"
    lost = "Its files and what it wrote are deleted with it. What it did stays."

    def may(self, session: Session) -> bool:
        return session.is_administrator

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        ask = client.get_processes
        try:
            # The least that tells whether it is allowed
            await ask(size=1)
        except DSpaceApiError as error:
            if error.dspace_error.status != 403:
                raise
            # Who only administers a collection sees what they started
            ask = client.get_own_processes
        if not text:
            found = await ask(page=page, size=size)
            return [self.record(one) for one in found.objects], found.page.totalElements
        newest: list[Record] = []
        async for one in client.iterate(await ask(size=100)):
            newest.append(self.record(one))
            if len(newest) == SEARCHED:
                break
        return pick(newest, text, page, size)

    @staticmethod
    def record(process: Process) -> Record:
        state, style = processes.state_of(process)
        about = " · ".join(
            part
            for part in (
                processes.when(process.startTime or process.creationTime),
                processes.took(process),
                processes.told(process),
            )
            if part
        )
        stays = "" if processes.is_over(process) else "It is still running, and the server keeps it until it is over."
        return Record(process, processes.name_of(process), about, state, stays, style)

    def moves_on(self, records: Sequence[Record]) -> bool:
        return any(not processes.is_over(one.obj) for one in records)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return processes.ProcessScreen(record.obj, tab)

    def add(self, screen: ServerScreen, done: Callable[[Any], None]) -> None:
        """Choose a script, and then what it is told."""
        client = screen.client

        async def find(text: str) -> list[Any]:
            scripts = await every(client, client.get_scripts(size=100))
            return [one for one in scripts if text.lower() in f"{one.name} {one.description}".lower()]

        def chosen(script: Any) -> None:
            if script:
                screen.run_worker(self.prepare(screen, script.name, done), group="change")

        def label(script: Any) -> Content:
            about = objects.one_line(script.description)
            return Content.assemble(objects.one_line(script.name), (f"  {about}", "$foreground 60%"))

        screen.app.push_screen(Finder("Run a script", "Type its name", find, label), chosen)

    async def prepare(self, screen: ServerScreen, name: str, done: Callable[[Any], None]) -> None:
        try:
            script = await screen.app.ask(screen.client.get_script, name)
        except ServerProblem as problem:
            screen.notify(str(problem), severity="error", markup=False)
            return
        form = processes.script_form(screen.client, script)
        screen.app.push_screen(form, lambda saved: done(form.saved) if saved else None)

    async def delete(self, client: AsyncDSpaceClient, obj: Process) -> None:
        await client.delete_process(obj)


async def is_on(client: AsyncDSpaceClient, setting: str) -> bool:
    """Whether a part of the server that can be off is on."""
    try:
        return "true" in await client.get_configuration(setting)
    except DSpaceApiError as error:
        if error.dspace_error.status == 404:
            return False
        raise


# The parts of the server, by the names that it gives them. The others only get readable
PARTS = {
    "db": "Database",
    "geoIp": "Location of the visitors",
    "ldap": "LDAP",
    "seo": "Search engines",
    "solrAuthorityCore": "Index of authorities",
    "solrOaiCore": "Index of OAI-PMH",
    "solrSearchCore": "Index of the search",
    "solrStatisticsCore": "Index of the statistics",
    "ssl": "Certificates",
}
# From the best to the worst
STATES = {"UP": "works", "UP_WITH_ISSUES": "has issues", "UNKNOWN": "unknown", "OUT_OF_SERVICE": "off", "DOWN": "down"}

COLORS = {"works": "$text-success", "down": "$text-error"}


def flat(things: dict[str, Any], before: str = "") -> Iterable[tuple[str, str]]:
    """What a server says about itself, one line each."""
    for name, value in things.items():
        label = f"{before} {objects.readable(name).lower()}" if before else objects.readable(name)
        if isinstance(value, dict):
            yield from flat(value, label)
        elif isinstance(value, list):
            if value:
                yield label, ", ".join(objects.one_line(str(one)) for one in value)
        elif value not in (None, ""):
            yield label, objects.one_line(str(value))


class Part:
    """A part of the server, and how it is."""

    def __init__(self, name: str, health: Health, facts: Sequence[tuple[str, str]] = ()):
        self.id = name
        self.name = PARTS.get(name) or objects.readable(name)
        self.state = STATES.get(health.status, health.status.lower())
        self.badness = list(STATES).index(health.status) if health.status in STATES else 2
        self.facts = [*facts, *flat(health.details)]
        for inner, one in health.components.items():
            self.facts += [(objects.readable(inner), STATES.get(one.status, one.status)), *flat(one.details)]


class Parts(Section):
    """How each part of the server is."""

    name = "Health"
    group = "system"
    one = "part of the server"
    hint = "Type to find a part"
    creates = False
    deletes = False

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        health, info = await together(lambda ask: ask(), (client.get_health, client.get_server_info))
        if isinstance(health, Exception):
            raise health
        # The whole has the state of its worst part
        whole = Part("server", Health(status=health.status), [] if isinstance(info, Exception) else list(flat(info)))
        whole.name = "The whole server"
        parts = sorted((Part(*one) for one in health.components.items()), key=lambda one: (-one.badness, one.name))
        return pick([self.record(one) for one in (whole, *parts)], text, page, size)

    @staticmethod
    def record(part: Part) -> Record:
        # Only what is wrong deserves to be read in the list
        about = " ".join(value for _, value in part.facts) if part.badness else ""
        if part.id == "server":
            about = next((value for label, value in part.facts if label == "App version"), "")
            about = f"DSpace {about}" if about else ""
        return Record(part, part.name, about, part.state, note_style=COLORS.get(part.state, "$text-warning"))

    def screen(self, record: Record, tab: str) -> ServerScreen:
        part = record.obj
        rows = [Row("State", part.state[:1].upper() + part.state[1:])]
        rows += [Row(label, value, help=f"{label}\n\n{value}") for label, value in part.facts]
        return FactsScreen(part.name, tab, rows)


class FactsScreen(ManageScreen):
    """Names with their values, only to read."""

    def __init__(self, title: str, tab: str, rows: Sequence[Row]):
        super().__init__(DSpaceObject(type="facts"), tab)
        self.title_text = title
        self.rows = rows

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(self.title_text)

    def action_reload(self) -> None:
        self.show_rows(self.rows, "The server says nothing about it.")


SESSIONS = {
    AlertSessions.ALL: "Everyone can go on using the site",
    AlertSessions.CURRENT: "Only who is logged in already, and administrators",
    AlertSessions.ADMIN: "Only administrators",
}
TIME = "%Y-%m-%d %H:%M"


def left(until: datetime) -> str:
    """How long there is until a time."""
    minutes = int((until - datetime.now(until.tzinfo)).total_seconds() // 60)
    if minutes < 1:
        return ""
    days, hours = minutes // 1440, minutes // 60 % 24
    parts = (f"{days} d" if days else "", f"{hours} h" if hours else "", f"{minutes % 60} min" if not days else "")
    return " ".join(part for part in parts if part)


class Alerts(Section):
    """The warning that everyone sees on the site. DSpace has only one."""

    name = "Alert for everyone"
    group = "system"
    one = "alert"
    hint = "There is only one"
    deletes = False

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        found = await client.get_alerts(size=size)
        records = [
            Record(
                one,
                objects.one_line(one.message),
                " · ".join(
                    part
                    for part in (
                        f"counts down to {one.countdownTo.astimezone():{TIME}}" if one.countdownTo else "",
                        SESSIONS.get(one.allowSessions, ""),
                    )
                    if part
                ),
                "on" if one.active else "off",
                note_style="$text-warning" if one.active else "$text-secondary",
            )
            for one in found.objects
        ]
        return pick(records, text, page, size)

    def add(self, screen: ServerScreen, done: Callable[[Any], None]) -> None:
        async def change() -> None:
            # A second one would be refused, so the one that is there changes
            found = await screen.fill(screen.query_one("#records"), self.find, screen.client, "", 0, 1)
            if found is not None:
                form = self.form(screen.client, next(iter(found[0]), None))
                screen.app.push_screen(form, lambda saved: done(form.saved) if saved else None)

        screen.run_worker(change(), group="change")

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        old = record.obj if record else SystemWideAlert(alertId=0, active=True, allowSessions=AlertSessions.ALL)
        until = f"{old.countdownTo.astimezone():{TIME}}" if old.countdownTo else ""
        boxes = {
            "message": Box("Message", objects.one_line(old.message), required=True),
            "active": Box("Show it now", old.active),
            "until": Box("Count down to", until, hint="Such as 2027-01-31 18:00, in your time"),
            "sessions": Box("Until it is over", old.allowSessions or AlertSessions.ALL, options=dict(SESSIONS)),
        }

        async def send(new: dict[str, Any]) -> SystemWideAlert:
            try:
                time = datetime.strptime(new["until"], TIME).astimezone() if new["until"] else None
            except ValueError as error:
                raise ServerProblem("Write the time as 2027-01-31 18:00.") from error
            sessions = AlertSessions(new["sessions"])
            if record is None:
                return await client.create_alert(new["message"], new["active"], time, sessions)
            changed = {"message": new["message"], "active": new["active"], "countdownTo": time}
            return await client.update_alert(old.model_copy(update=changed | {"allowSessions": sessions}))

        hint = "Everyone sees it at the top of the site, also who is not logged in."
        return Form("Alert for everyone", boxes, send, hint)


class Audit(Section):
    """What was done to the content, and by whom."""

    name = "Audit"
    group = "system"
    one = "event"
    hint = "Paste the uuid of something, to see only what was done to it"
    creates = False
    deletes = False
    optional = True

    async def available(self, client: AsyncDSpaceClient) -> bool:
        return await is_on(client, "audit.enabled")

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        newest = "timeStamp,desc"
        if text:
            found = await client.find_audit_events(text, page=page, size=size, sort=newest)
        else:
            found = await client.get_audit_events(page=page, size=size, sort=newest)
        events = found.objects
        names = await names_of(client, events)
        return [
            Record(
                event,
                f"{what(event)}: {names.get(event.subjectUUID, 'something that is gone')}",
                " · ".join(part for part in (names.get(event.epersonUUID, ""), change_in(event)) if part),
                processes.when(event.timeStamp),
            )
            for event in events
        ], found.page.totalElements

    def screen(self, record: Record, tab: str) -> ServerScreen:
        event = record.obj
        facts = {
            "When": processes.when(event.timeStamp),
            "What": what(event),
            "To": record.title.partition(": ")[2],
            "Its type": objects.readable(event.subjectType or ""),
            "Its uuid": event.subjectUUID,
            "With the type": objects.readable(event.objectType or ""),
            "With the uuid": event.objectUUID,
            "By": record.about.partition(" · ")[0] if event.epersonUUID else "The server",
            "Metadata field": (event.metadataField or "").replace("_", "."),
            "Value": objects.one_line(event.value),
            "Detail": objects.one_line(event.detail),
            "Checksum": objects.one_line(event.checksum),
        }
        rows = [Row(name, value, help=value) for name, value in facts.items() if value]
        return FactsScreen("Event", tab, rows)


def what(event: AuditEvent) -> str:
    """What was done, in words."""
    return objects.readable((event.eventType or "event").lower())


def change_in(event: AuditEvent) -> str:
    if event.metadataField:
        # The index of the server writes dc_title
        field = objects.one_line(event.metadataField).replace("_", ".")
        return f"{objects.one_line(event.action).lower()} {field}: {objects.one_line(event.value)}".strip()
    return objects.one_line(event.detail)


async def names_of(client: AsyncDSpaceClient, events: Iterable[AuditEvent]) -> dict[str, str]:
    """The names of what the events are about, for the ones that still exist."""
    people = {event.epersonUUID for event in events if event.epersonUUID}
    things = {event.subjectUUID for event in events if event.subjectUUID} - people

    async def find(uuid: str) -> DSpaceObject:
        return await (client.get_eperson if uuid in people else client.find_object)(uuid)

    uuids = [*people, *things]
    found = await together(find, uuids)
    return {
        uuid: objects.one_line(one.name) or objects.title(one)
        for uuid, one in zip(uuids, found, strict=True)
        if not isinstance(one, Exception)
    }


class Reports(Section):
    """The items that have something in common that is worth a look."""

    name = "Reports"
    group = "system"
    one = "report"
    hint = "Type to find a report"
    creates = False
    deletes = False
    optional = True

    async def available(self, client: AsyncDSpaceClient) -> bool:
        return await is_on(client, "contentreport.enable")

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        records = [
            Record(Report(one), label, "", group) for group, ones in REPORTS.items() for one, label in ones.items()
        ]
        return pick(records, text, page, size)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return ReportScreen(record.title, record.obj.filter, tab)


class Report:
    """One of the things to look for."""

    def __init__(self, what: ReportFilter):
        self.id = self.filter = what


REPORTS = {
    "items": {
        ReportFilter.IS_WITHDRAWN: "Withdrawn items",
        ReportFilter.IS_NOT_DISCOVERABLE: "Items that are not in the searches",
        ReportFilter.HAS_NO_ORIGINALS: "Items without files",
        ReportFilter.HAS_ONE_ORIGINAL: "Items with a single file",
        ReportFilter.HAS_MULTIPLE_ORIGINALS: "Items with several files",
    },
    "files": {
        ReportFilter.HAS_PDF_ORIGINAL: "Items with a PDF",
        ReportFilter.HAS_DOC_ORIGINAL: "Items with a document",
        ReportFilter.HAS_IMAGE_ORIGINAL: "Items with an image",
        ReportFilter.HAS_SMALL_PDF: "Items with a very small PDF",
        ReportFilter.HAS_LARGE_PDF: "Items with a very large PDF",
        ReportFilter.HAS_UNSUPPORTED_TYPE: "Items with a format that is not supported",
        ReportFilter.HAS_DOC_WITHOUT_TEXT: "Items with a document that has no extracted text",
    },
    "thumbnails": {
        ReportFilter.HAS_ORIGINAL_WITHOUT_THUMBNAIL: "Items with a file without a thumbnail",
        ReportFilter.HAS_INVALID_THUMBNAIL_NAME: "Items with a thumbnail of another file",
    },
    "access": {
        ReportFilter.HAS_RESTRICTED_ORIGINAL: "Items with a file that not everyone can open",
        ReportFilter.HAS_RESTRICTED_THUMBNAIL: "Items with a thumbnail that not everyone can see",
        ReportFilter.HAS_RESTRICTED_METADATA: "Items with metadata that not everyone can see",
        ReportFilter.NO_LICENSE: "Items without a license",
    },
}


class ReportScreen(ManageScreen):
    """How many items of each collection a report finds, and which ones."""

    NAME = "Report"

    def __init__(self, title: str, what: ReportFilter, tab: str):
        super().__init__(DSpaceObject(type="report"), tab)
        self.title_text = title
        self.what = what

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(self.title_text)

    async def load(self) -> None:
        """The server looks at every item, so this can take long in a big repository."""
        widget = self.query_one("#form", FormList)
        found = await self.fill(widget, self.client.get_collection_report, [self.what])
        if found is None:
            return
        lines = sorted(
            (one for one in found.collections if one.all_filters_value), key=lambda one: -one.all_filters_value
        )
        total = found.summary.all_filters_value if found.summary else sum(one.all_filters_value for one in lines)
        rows = [
            Row(
                f"{total:,} in {len(lines):,} collections" if len(lines) != 1 else f"{total:,} in 1 collection",
                is_heading=True,
            )
        ]
        rows += [
            Row(
                objects.one_line(one.label),
                f"{one.all_filters_value:,} of {one.nb_total_items:,}",
                help=f"{objects.one_line(one.label)}\n\nin {objects.one_line(one.community_label)}\n\n"
                "Press enter to see the items.",
                open=lambda one=one: self.app.push_screen(
                    ReportItemsScreen(f"{self.title_text} in {objects.one_line(one.label)}", self.what, one, self.tab)
                ),
            )
            for one in lines
        ]
        self.show_rows(rows, "No item is like this.")


class ReportItemsScreen(ManageScreen):
    """The items of a collection that a report finds."""

    # How many items the server looks at in each request
    SIZE = 100

    def __init__(self, title: str, what: ReportFilter, line: CollectionReportLine, tab: str):
        super().__init__(DSpaceObject(type="report"), tab)
        self.title_text = title
        self.what = what
        self.line = line

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(self.title_text)

    async def find(self) -> list[DSpaceObject]:
        client, items, page = self.client, [], 0
        collection = await client.find_by_identifier(self.line.handle)
        while len(items) < min(self.line.all_filters_value, processes.LINES):
            # The pages are of all the items, and each one has only the ones that the report wants
            found = await client.get_item_report(
                filters=[self.what], collections=[collection], page=page, size=self.SIZE
            )
            items += found.items
            page += 1
            if page * self.SIZE >= found.itemCount:
                break
        return items

    async def load(self) -> None:
        if (items := await self.fill(self.query_one("#form", FormList), self.find)) is not None:
            rows = [
                Row(
                    objects.title(item),
                    "; ".join(objects.authors(item)) or objects.first(item, "dc.date.issued"),
                    open=lambda item=item: self.app.open_item(item),
                )
                for item in items
            ]
            self.show_rows(rows, "No item is like this any more.")
