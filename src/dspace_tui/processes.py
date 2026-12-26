"""The scripts of the server, and the processes that run them."""

import asyncio
import re
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceBitstream
from dspace.dspace_objects import Process
from dspace.dspace_objects import ProcessStatus
from dspace.dspace_objects import Script
from dspace.dspace_objects import ScriptParameter
from textual.app import App
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import VerticalScroll
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import OptionList
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.manage import attempt
from dspace_tui.motion import moves
from dspace_tui.motion import spinner
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# How often to look at one that is running, in seconds
PAUSE = 2
# What a script writes can be endless, and the end is what says how it went
LINES = 2000
STATES = {
    ProcessStatus.SCHEDULED: ("waiting", "$text-warning"),
    ProcessStatus.RUNNING: ("running", "$text-accent"),
    ProcessStatus.COMPLETED: ("done", "$text-success"),
    ProcessStatus.FAILED: ("failed", "$text-error"),
}
# A script that was refused stays in the list without a state
NEVER = ("never started", "$text-error")
# What nobody can bring back after some scripts
LOSES = {
    "metadata-deletion": "Every value of the field is deleted from the whole repository, for good.",
    "object-deletion": "The item, collection or community is deleted for good, with all that is in it.",
    "process-cleaner": "The old processes are deleted, with their files and with what they wrote.",
}
# The way that DSpace writes a line: when, how serious, by whom, and what
LINE = re.compile(r"\d{4}-\d\d-\d\d[T ](\d\d:\d\d:\d\d)\S* +([A-Z]+) +\S+ - \d+ @ (.*)")
SERIOUS = {"ERROR": "$text-error", "FATAL": "$text-error", "WARN": "$text-warning", "WARNING": "$text-warning"}


def state_of(process: Process) -> tuple[str, str]:
    return STATES.get(process.processStatus, NEVER)


def is_over(process: Process) -> bool:
    return process.processStatus not in (ProcessStatus.SCHEDULED, ProcessStatus.RUNNING)


def name_of(process: Process) -> str:
    return f"{objects.one_line(process.scriptName)} #{process.processId}"


def when(time: datetime | None) -> str:
    """A time of the server, in the time of this computer."""
    return f"{time.astimezone():%Y-%m-%d %H:%M}" if time else ""


def told(process: Process) -> str:
    """What a process was told when it started, as in a command line."""
    return " ".join(
        part for one in process.parameters for part in (objects.one_line(one.name), objects.one_line(one.value)) if part
    )


def took(process: Process, now: datetime | None = None) -> str:
    """For how long it ran."""
    if process.startTime is None:
        return ""
    end = process.endTime or (now or datetime.now(UTC) if not is_over(process) else process.startTime)
    seconds = max(int((end - process.startTime) / timedelta(seconds=1)), 0)
    if seconds < 1:
        return "less than a second"
    hours, minutes = seconds // 3600, seconds // 60 % 60
    parts = (f"{hours} h" if hours else "", f"{minutes} min" if minutes else "", f"{seconds % 60} s")
    return " ".join(part for part in parts[: 2 if hours else 3] if part)


def written(text: str) -> Content:
    """What a script wrote, easier to read."""
    lines = objects.clean(text).splitlines()
    shown = [Content.styled(f"… {len(lines) - LINES:,} lines before", "$foreground 60%")] if len(lines) > LINES else []
    for line in lines[-LINES:]:
        if found := LINE.fullmatch(line):
            time, level, what = found.groups()
            shown.append(Content.assemble((time, "$foreground 40%"), "  ", (what, SERIOUS.get(level, ""))))
        else:
            shown.append(Content(line))
    return Content("\n").join(shown)


# Starting one


async def run(
    client: AsyncDSpaceClient, name: str, parameters: dict[str, Any], files: dict[str, Any] | None = None
) -> Process:
    """Start a script. The server doesn't say what is wrong with what it is told, only that something is."""
    try:
        return await client.run_script(name, parameters, files)
    except DSpaceApiError as error:
        if error.dspace_error.status == 400:
            raise ServerProblem("The script refuses this. One of the values is missing or wrong.") from error
        raise


def boxes_of(script: Script) -> dict[str, Box]:
    """What a script can be told, for a form. The mandatory ones come first."""
    boxes = {}
    for one in sorted(script.parameters, key=lambda one: not one.mandatory):
        if one.name == "-h":
            continue
        label = objects.one_line(one.description) or objects.one_line(one.nameLong) or one.name
        kind = (one.type or "").lower()
        boxes[key_of(one)] = Box(
            f"{one.name}  {label[:1].upper()}{label[1:]}",
            False if kind == "boolean" else "",
            is_file=kind in ("inputstream", "file"),
            required=one.mandatory and kind != "boolean",
        )
    return boxes


def key_of(parameter: ScriptParameter) -> str:
    """The name of a parameter, for the box that has its value."""
    return "p" + re.sub(r"\W", "_", parameter.name)


class ScriptForm(Form):
    """What a script is told. The process that it starts is in ``saved``."""

    BINDINGS = [Binding("ctrl+s", "save", "Run", priority=True)]
    DOING = "Starting…"

    def __init__(self, title: str, boxes: dict[str, Box], send: Any, hint: str = "", loses: str = ""):
        super().__init__(title, boxes, send, hint)
        # What nobody can bring back after it
        self.loses = loses

    async def is_sure(self) -> bool:
        question = Question(self.title_text, self.loses, "Run it", loses_something=True)
        return not self.loses or bool(await self.app.push_screen_wait(question))


def script_form(client: AsyncDSpaceClient, script: Script) -> ScriptForm:
    """To start any script with what it can be told."""

    async def start(new: dict[str, Any]) -> Process:
        parameters, files = {}, {}
        for one in script.parameters:
            value = new.get(key_of(one))
            if isinstance(value, Path):
                files[one.name] = value
            elif value:
                parameters[one.name] = value
        return await run(client, script.name, parameters, files)

    title = f"Run {objects.one_line(script.name)}"
    about = objects.one_line(script.description)
    return ScriptForm(title, boxes_of(script), start, about, LOSES.get(script.name, ""))


def follow(screen: ServerScreen, process: Process) -> None:
    """Show a process that was just started."""
    screen.app.push_screen(ProcessScreen(process, screen.app.tab), lambda _: screen.action_reload())


def begin(screen: ServerScreen, name: str, parameters: dict[str, Any], files: dict[str, Any] | None = None) -> None:
    """Start a script that needs nothing else, and show how it goes."""
    client = screen.client

    async def start() -> None:
        started: list[Process] = []

        async def do() -> None:
            started.append(await run(client, name, parameters, files))

        if await attempt(screen, do):
            follow(screen, started[0])

    screen.run_worker(start(), group="change")


async def see_off(app: App, process: Process) -> None:
    """Say how a process ended when nobody is looking at it."""
    client = app.client
    while not is_over(process):
        await asyncio.sleep(PAUSE)
        # Another login has another client, and this one is closed
        if app.client is not client:
            return
        try:
            process = await app.ask(client.get_process, process)
        except ServerProblem:
            return
    if isinstance(app.screen, ProcessScreen) and app.screen.process.processId == process.processId:
        return
    failed = process.processStatus != ProcessStatus.COMPLETED
    state, _ = state_of(process)
    app.notify(f"{name_of(process)}: {state}", severity="error" if failed else "information", markup=False)


class ProcessScreen(ServerScreen):
    """How a process goes, what it writes and the files that it made."""

    AUTO_FOCUS = "#form"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("delete", "delete", "Delete", key_display="del"),
        *QUIET,
    ]

    def __init__(self, process: Process, tab: str):
        super().__init__()
        self.process = process
        self.tab = tab
        self.files: list[DSpaceBitstream] = []
        self.person = ""

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            yield ProcessList(id="form", classes="box")
            with Log(id="log", classes="box"):
                yield Static(id="output", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#form").border_title = Content(name_of(self.process))
        self.query_one("#log").border_title = "What it wrote"
        self.timer = self.set_interval(1 / 12, self.turn, pause=True)
        self.show()
        # What is known of it is there already
        self.filled.add(self.query_one("#form"))
        self.action_reload()

    def action_reload(self) -> None:
        self.start(self.load())

    async def find(self) -> tuple[Process, list[DSpaceBitstream], str]:
        client = self.client
        process = await client.get_process(self.process)
        files, output = await asyncio.gather(
            every(client, client.get_process_files(process, size=100)), client.get_process_output(process)
        )
        return process, files, output

    async def load(self) -> None:
        """Look at it until it is over."""
        form = self.query_one("#form", FormList)
        found = await self.fill(form, self.find)
        self.run_worker(self.find_person(), group="person", exclusive=True)
        # Some servers say that it is over a moment before they have what it wrote
        more = 2
        while found and self.is_there:
            self.process, self.files, output = found
            self.show(output)
            if is_over(self.process):
                more -= 1
                if output.strip() or not more:
                    return
            await asyncio.sleep(PAUSE)
            try:
                found = await self.app.ask(self.find)
            except ServerProblem as problem:
                if not self.is_there:
                    return
                self.timer.pause()
                self.query_one("#form").border_subtitle = ""
                self.notify(f"{problem} Press r to look again.", severity="error", markup=False)
                return

    def on_unmount(self) -> None:
        if not is_over(self.process):
            self.app.run_worker(see_off(self.app, self.process))

    async def find_person(self) -> None:
        """Who started it. Only administrators can see it, and it is not worth a message when it fails."""
        if self.process.userId and not self.person:
            try:
                person = await self.app.ask(self.client.get_eperson, self.process.userId)
            except ServerProblem:
                return
            self.person = objects.one_line(person.name)
            if self.is_there:
                self.show()

    @property
    def is_there(self) -> bool:
        """An answer can come when the person is leaving, and then the lists are gone before the screen is."""
        return bool(self.query("#form"))

    def turn(self) -> None:
        if not self.is_there:
            return
        state, style = state_of(self.process)
        self.query_one("#form").border_subtitle = Content.styled(f"{spinner()} {state}", style)

    def show(self, output: str | None = None) -> None:
        process = self.process
        state, style = state_of(process)
        if is_over(process):
            self.timer.pause()
        elif moves(self):
            self.timer.resume()
        self.query_one("#form").border_subtitle = Content.styled(state, style)
        rows = [
            Row("This process", is_heading=True),
            Row("State", state[:1].upper() + state[1:]),
            Row("Script", objects.one_line(process.scriptName)),
            Row("Told", told(process), help=told(process)),
            Row("Started", when(process.startTime or process.creationTime)),
            Row("Took" if is_over(process) else "Running for", took(process)),
        ]
        rows += [Row("By", self.person)] if self.person else []
        # The log is at the right side already
        log = f"{process.processId}-{process.scriptName}.log"
        files = [file for file in self.files if file.name != log]
        if files:
            rows.append(Row("Files", is_heading=True))
            rows += [
                Row(
                    objects.one_line(file.name) or "Without a name",
                    objects.file_size(file.sizeBytes),
                    open=lambda file=file: self.app.download(file),
                )
                for file in files
            ]
        form = self.query_one("#form", ProcessList)
        was_on = form.current.label if form.current else ""
        had_files = any(row.open for row in form.rows)
        form.show(rows)
        if files and not had_files:
            # What the person came for
            form.highlighted = form.first(lambda row: row.open is not None)
        elif was_on:
            # The lines above it can be more now
            form.highlighted = form.first(lambda row: row.label == was_on) or form.highlighted
        if output is not None:
            nothing = "It wrote nothing." if is_over(process) else "Nothing yet. Some servers show it only at the end."
            self.query_one("#output", Static).update(
                written(output) if output.strip() else Content.styled(nothing, "$foreground 60%")
            )
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # The server keeps the ones that are running
        return is_over(self.process) if action == "delete" else True

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        row = self.query_one("#form", FormList).current
        if row and row.open:
            row.open()

    def on_option_list_option_highlighted(self) -> None:
        self.refresh_bindings()

    def action_delete(self) -> None:
        async def delete() -> None:
            done = f"{name_of(self.process)} was deleted"
            if await attempt(self, self.client.delete_process, self.process, done=done):
                self.dismiss()

        def answer(yes: bool | None) -> None:
            if yes:
                self.run_worker(delete(), group="change")

        text = f"{name_of(self.process)}\n\nIts files and what it wrote are deleted with it. What it did stays."
        self.app.push_screen(Question("Delete this process", text, "Delete it", loses_something=True), answer)


class Log(VerticalScroll):
    """What a script writes. The end stays on the screen, unless the person is reading something above it."""

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.follows = True

    def on_mount(self) -> None:
        self.watch(self, "scroll_y", self.look_where, init=False)
        # The lines can get longer or shorter after they are drawn, when the scrollbar comes
        self.watch(self, "virtual_size", self.go_on, init=False)

    def look_where(self) -> None:
        self.follows = self.scroll_y >= self.max_scroll_y

    def go_on(self) -> None:
        if self.follows:
            self.scroll_end(animate=False)


class ProcessList(FormList):
    """What is known of a process, and its files."""

    BINDINGS = [Binding("enter", "select", "Download")]
    LABEL = 40
    SHARE = 0.5

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return bool(self.current and self.current.open) if action == "select" else True
