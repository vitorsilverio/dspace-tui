"""COAR Notify: the services that the repository exchanges messages with, such as the ones for peer reviews."""

import json
from collections.abc import Iterable
from ipaddress import ip_address
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace.dspace_objects import NotifyMessage
from dspace.dspace_objects import NotifyPattern
from dspace.dspace_objects import NotifyRequest
from dspace.dspace_objects import NotifyService
from textual.binding import Binding
from textual.content import Content

from dspace_tui import objects
from dspace_tui import processes
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import attempt
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.session import Session
from dspace_tui.widgets import ServerScreen

# How many messages a word is looked for in, because the server can't search them
SEARCHED = 1000
# What can be asked from a service, as in the web interface
PATTERNS = {
    "request-review": "Review",
    "request-endorsement": "Endorsement",
    "request-ingest": "Copy to it",
    "announce-relationship": "Link to a related work",
}
WHEN = {
    "no": "No",
    "asked": "When someone asks for it in a submission",
    "always": "For every new item, without anybody asking",
}
# The states of a message, and whether it is waiting, done or needs someone
STATES = {
    "QUEUE_STATUS_QUEUED": ("waiting", "$text-warning"),
    "QUEUE_STATUS_QUEUED_FOR_RETRY": ("waiting", "$text-warning"),
    "QUEUE_STATUS_PROCESSING": ("in progress", "$text-accent"),
    "QUEUE_STATUS_PROCESSED": ("done", "$text-success"),
    "QUEUE_STATUS_FAILED": ("failed", "$text-error"),
    "QUEUE_STATUS_UNTRUSTED": ("not trusted", "$text-error"),
    "QUEUE_STATUS_UNTRUSTED_IP": ("not trusted", "$text-error"),
    "QUEUE_STATUS_UNMAPPED_ACTION": ("not understood", "$text-error"),
}


def pattern_name(pattern: str) -> str:
    return PATTERNS.get(pattern) or objects.readable(pattern)


def filter_name(name: str) -> str:
    return objects.readable(name.removesuffix("_condition").removesuffix("_filter"))


def is_on(session: Session | None) -> bool:
    """Whether the server exchanges messages at all."""
    return session is not None and "coarNotifyEnabled" in session.may


class Services(Section):
    """The systems on the other side."""

    name = "Notify services"
    group = "integrations"
    one = "service"
    hint = "Type the name of a service"
    lost = "The repository forgets it, and takes no more messages from it."

    def may(self, session: Session) -> bool:
        return super().may(session) and is_on(session)

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        records = [
            Record(
                one,
                objects.one_line(one.name),
                " · ".join(
                    part
                    for part in (
                        objects.one_line(one.description),
                        ", ".join(pattern_name(each.pattern).lower() for each in one.notifyServiceInboundPatterns),
                    )
                    if part
                ),
                "on" if one.enabled else "off",
                note_style="$text-success" if one.enabled else "$text-secondary",
            )
            for one in await every(client, client.get_notify_services(size=100))
        ]
        return pick(records, text, page, size)

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        async def create(new: dict[str, Any]) -> NotifyService:
            found = read_service(new)
            if await client.find_notify_service(found["ldnUrl"]):
                raise ServerProblem("There is a service with this inbox already.")
            return await client.create_notify_service(
                found["name"],
                found["ldnUrl"],
                found["lowerIp"],
                found["upperIp"],
                url=found["url"],
                description=found["description"],
                score=found["score"],
                enabled=found["enabled"],
            )

        return Form("New service", service_boxes(), create, "What it can be asked for comes next.")

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return ServiceScreen(record.obj, tab)

    async def delete(self, client: AsyncDSpaceClient, obj: NotifyService) -> None:
        await client.delete_notify_service(obj)


def service_boxes(old: NotifyService | None = None) -> dict[str, Box]:
    def text(name: str) -> str:
        return objects.one_line(getattr(old, name)) if old else ""

    score = f"{old.score:g}" if old and old.score is not None else ""
    return {
        "name": Box("Name", text("name"), required=True),
        "description": Box("Description", text("description")),
        "url": Box("Its page", text("url"), hint="Such as https://example.org"),
        "ldnUrl": Box("Its inbox, where it receives messages", text("ldnUrl"), hint="An address", required=True),
        "lowerIp": Box(
            "Its messages come from this IP address…", text("lowerIp"), hint="Such as 192.0.2.1", required=True
        ),
        "upperIp": Box("…to this one", text("upperIp"), hint="The same one, if it has only one"),
        "score": Box("How much to trust it", score, hint="From 0 to 1"),
        "enabled": Box("Exchange messages with it now", old.enabled if old else True),
    }


def read_service(new: dict[str, Any]) -> dict[str, Any]:
    """What was written in the form, as the server wants it."""
    lower, upper = new["lowerIp"], new["upperIp"] or new["lowerIp"]
    try:
        if ip_address(lower) > ip_address(upper):
            raise ServerProblem("The first IP address is after the last one.")
    except (ValueError, TypeError) as error:
        raise ServerProblem("Write the IP addresses as 192.0.2.1.") from error
    try:
        score = float(new["score"].replace(",", ".")) if new["score"] else None
    except ValueError:
        score = -1
    if score is not None and not 0 <= score <= 1:
        raise ServerProblem("Write how much to trust it as a number from 0 to 1, such as 0.5.")
    return new | {
        "lowerIp": lower,
        "upperIp": upper,
        "score": score,
        "url": new["url"] or None,
        "description": new["description"] or None,
    }


class ServiceScreen(ManageScreen):
    """A service, and what it can be asked for."""

    def __init__(self, service: NotifyService, tab: str):
        super().__init__(DSpaceObject(type="service", name=service.name), tab)
        self.service = service

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(f"Service: {objects.one_line(self.service.name)}")

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), self.client.get_notify_service, self.service)
        if found:
            self.service = found
            self.show()

    def show(self) -> None:
        service = self.service
        addresses = " to ".join(dict.fromkeys(filter(None, (service.lowerIp, service.upperIp))))
        facts = {
            "Name": service.name,
            "Description": service.description,
            "Its page": service.url,
            "Its inbox": service.ldnUrl,
            "IP addresses": addresses,
            "Trust": f"{service.score:g}" if service.score is not None else "",
            "Exchanges messages": "Yes" if service.enabled else "No",
        }
        rows = [Row("This service", is_heading=True)]
        rows += [
            Row(
                name,
                objects.one_line(value),
                help=f"{objects.one_line(value)}\n\nPress enter to change it.".strip(),
                open=self.edit,
            )
            for name, value in facts.items()
        ]
        rows.append(Row("What it can be asked for", is_heading=True))
        accepted = {one.pattern: one for one in service.notifyServiceInboundPatterns}
        for name in dict.fromkeys((*PATTERNS, *accepted)):
            one = accepted.get(name)
            value = WHEN["no" if one is None else "always" if one.automatic else "asked"]
            if one and one.constraint:
                value += f", if it passes the filter {filter_name(one.constraint).lower()}"
            rows.append(
                Row(
                    pattern_name(name),
                    value,
                    help=f"{pattern_name(name)}\n\n{value}.\n\nPress enter to change it.",
                    open=lambda name=name, one=one: self.run_worker(self.change_pattern(name, one), group="change"),
                )
            )
        self.show_rows(rows)

    def edit(self) -> None:
        async def send(new: dict[str, Any]) -> NotifyService:
            return await self.client.update_notify_service(self.service.model_copy(update=read_service(new)))

        self.app.push_screen(Form("Edit this service", service_boxes(self.service), send), self.reload_after)

    async def change_pattern(self, name: str, old: NotifyPattern | None) -> None:
        client = self.client
        try:
            filters = await self.app.ask(every, client, client.get_item_filters(size=100))
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        # One that is in use stays, even if the server doesn't have it any more
        names = dict.fromkeys([*([old.constraint] if old and old.constraint else []), *(one.id for one in filters)])
        boxes = {
            "when": Box(
                "Send it a request", "no" if old is None else "always" if old.automatic else "asked", options=dict(WHEN)
            ),
            "filter": Box(
                "Only for the items that pass this filter of the server",
                old.constraint if old else "",
                options={"": "Any item", **{one: filter_name(one) for one in names}},
            ),
        }

        async def send(new: dict[str, str]) -> NotifyService:
            patterns = [one for one in self.service.notifyServiceInboundPatterns if one.pattern != name]
            if new["when"] != "no":
                automatic = new["when"] == "always"
                patterns.append(NotifyPattern(pattern=name, constraint=new["filter"], automatic=automatic))
            changed = self.service.model_copy(update={"notifyServiceInboundPatterns": patterns})
            return await client.update_notify_service(changed)

        self.app.push_screen(Form(pattern_name(name), boxes, send), self.reload_after)


class Letter:
    """A message, with the names of what it is about."""

    def __init__(self, message: NotifyMessage, service: str, item: DSpaceObject | None):
        self.id = message.id
        self.message = message
        self.service = service
        self.item = item
        self.is_ours = message.notificationType == "Outgoing"

    @property
    def subject(self) -> str:
        """What it is, such as an offer of a review."""
        kind = (self.message.coarNotifyType or "").rpartition(":")[2].removesuffix("Action")
        what = objects.readable(self.message.activityStreamType or "Message")
        return f"{what}, {objects.readable(kind).lower()}" if kind else what

    @property
    def state(self) -> tuple[str, str]:
        label = self.message.queueStatusLabel or ""
        return STATES.get(label) or (objects.readable(label.removeprefix("QUEUE_STATUS_")).lower(), "$text-warning")


class Messages(Section):
    """What was sent and received."""

    name = "Notify messages"
    group = "integrations"
    one = "message"
    hint = "Type a service or a state, such as failed"
    creates = False
    deletes = False

    def may(self, session: Session) -> bool:
        return super().may(session) and is_on(session)

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        # The server has no order for them, and the last ones are what matters
        found: list[NotifyMessage] = []
        async for one in client.iterate(await client.get_notify_messages(size=100)):
            found.append(one)
            if len(found) == SEARCHED:
                break
        found.sort(key=lambda one: one.queueLastStartTime.timestamp() if one.queueLastStartTime else 0, reverse=True)
        services = {
            one.id: objects.one_line(one.name) for one in await every(client, client.get_notify_services(size=100))
        }

        def letter(message: NotifyMessage, item: DSpaceObject | None = None) -> Letter:
            other = message.target if message.notificationType == "Outgoing" else message.origin
            return Letter(message, services.get(other, "a service that is gone"), item)

        records, total = pick([self.record(letter(one)) for one in found], text, page, size)
        messages = [record.obj.message for record in records]
        items = await together(lambda one: self.item_of(client, one), messages)
        return [
            self.record(letter(message, None if isinstance(item, Exception) else item))
            for message, item in zip(messages, items, strict=True)
        ], total

    @staticmethod
    async def item_of(client: AsyncDSpaceClient, message: NotifyMessage) -> DSpaceObject | None:
        uuid = message.object or message.context
        return await client.get_item(uuid) if uuid else None

    @staticmethod
    def record(letter: Letter) -> Record:
        state, style = letter.state
        about = f"{'to' if letter.is_ours else 'from'} {letter.service}"
        if letter.item:
            about += f" · {objects.title(letter.item)}"
        if time := processes.when(letter.message.queueLastStartTime):
            about = f"{time} · {about}"
        return Record(letter, letter.subject, about, state, note_style=style)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return MessageScreen(record.obj, tab)


class MessageScreen(ManageScreen):
    """A message, as it went."""

    BINDINGS = [Binding("a", "again", "Try again")]

    def __init__(self, letter: Letter, tab: str):
        super().__init__(DSpaceObject(type="message"), tab)
        self.letter = letter

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(self.letter.subject)

    async def load(self) -> None:
        widget, old = self.query_one("#form", FormList), self.letter
        if found := await self.fill(widget, self.client.get_notify_message, old.message):
            self.letter = Letter(found, old.service, old.item)
            self.show_rows(self.rows())

    def rows(self) -> list[Row]:
        letter, message = self.letter, self.letter.message
        state = letter.state[0]
        try:
            text = json.dumps(json.loads(message.message or ""), indent=2, ensure_ascii=False)
        except ValueError:
            text = message.message or ""
        item = letter.item
        facts = {
            "To" if letter.is_ours else "From": letter.service,
            "State": state[:1].upper() + state[1:],
            "Attempts": str(message.queueAttempts or 0),
            "Last attempt": processes.when(message.queueLastStartTime),
        }
        rows = [Row(name, value, help=value) for name, value in facts.items() if value]
        if item:
            help = f"{objects.title(item)}\n\nPress enter to open it."
            rows.append(Row("About", objects.title(item), help=help, open=lambda: self.app.open_item(item)))
        text = objects.clean(text)
        # It is longer than what fits beside the list
        read = Question("Message", text, "Close")
        rows.append(Row("Message", "Press enter to read it", help=text, open=lambda: self.app.push_screen(read)))
        return rows

    def action_again(self) -> None:
        async def work() -> None:
            done = "The server tries again in a few minutes"
            await attempt(self, self.client.retry_notify_message, self.letter.message, done=done)
            self.action_reload()

        self.run_worker(work(), group="change")


def told(requests: Iterable[NotifyRequest]) -> str:
    """What came of the requests about an item, one a line."""
    return "\n".join(
        f"{objects.readable(one.offerType or 'request')}: {objects.one_line(one.serviceName)}, "
        f"{objects.readable(one.status or 'requested').lower()}"
        for one in requests
    )
