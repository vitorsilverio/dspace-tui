"""Small questions on top of a screen."""

from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dspace import DSpaceObject
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widgets import DirectoryTree
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Select
from textual.widgets import Static
from textual.widgets import TextArea
from textual.widgets.option_list import Option

from dspace_tui.account import LoginScreen
from dspace_tui.connection import LoginEnded
from dspace_tui.connection import ServerProblem
from dspace_tui.motion import Status
from dspace_tui.widgets import ServerList


class Choice(ModalScreen[str | None]):
    """One of a few options."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]

    def __init__(self, title: str, choices: dict[str, str], current: str | None = None):
        super().__init__()
        self.title_text = title
        self.choices = choices
        self.current = current

    def compose(self) -> ComposeResult:
        options = [
            Option(Content(f"{'●' if value == self.current else ' '} {label}")) for value, label in self.choices.items()
        ]
        widget = OptionList(*options, classes="box")
        widget.border_title = Content(self.title_text)
        yield widget

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(list(self.choices)[event.option_index])


class Question(ModalScreen[bool]):
    """Whether to do something that can't be undone. Without a yes, it is only a text to read."""

    BINDINGS = [
        Binding("escape", "dismiss(False)", "Back"),
        Binding("pageup", "read(-1)", "Up", priority=True),
        Binding("pagedown", "read(1)", "Down", priority=True),
    ]

    def __init__(self, title: str, text: str, yes: str = "", loses_something: bool = False):
        super().__init__()
        self.title_text = title
        self.text = text
        self.yes = yes
        self.loses_something = loses_something

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = Content(self.title_text)
            with VerticalScroll(id="text", can_focus=False):
                yield Static(self.text, markup=False)
            yield OptionList(*([Content(self.yes), "Cancel"] if self.yes else ["Close"]), classes="box")
        yield Footer()

    def on_mount(self) -> None:
        # Pressing enter twice should not delete anything
        self.query_one(OptionList).highlighted = 1 if self.loses_something else 0
        self.query_one(OptionList).focus()
        # Whether the text is longer than the window is only known after it is drawn
        self.call_after_refresh(self.refresh_bindings)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return self.query_one("#text").max_scroll_y > 0 if action == "read" and self.query("#text") else True

    def action_read(self, pages: int) -> None:
        text = self.query_one("#text")
        text.scroll_relative(y=pages * (text.size.height - 1), animate=False)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(bool(self.yes) and event.option_index == 0)


class Editor(ModalScreen[bool]):
    """Something to write, which stays open until the server accepted it. The answer is whether it was saved."""

    BINDINGS = [
        Binding("escape", "leave", "Back"),
        Binding("ctrl+s", "save", "Save", priority=True),
    ]
    DOING = "Saving…"

    def __init__(self, title: str, hint: str = ""):
        super().__init__()
        self.title_text = title
        self.hint = hint
        self.saving = False

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = Content(self.title_text)
            hint = Static(self.hint, classes="note", markup=False)
            hint.display = bool(self.hint)
            yield hint
            yield from self.compose_fields()
            yield Status(classes="message")
        yield Footer()

    def compose_fields(self) -> ComposeResult:
        """What to fill in."""
        yield from ()

    @property
    def changed(self) -> bool:
        """Whether something would be lost by leaving."""
        return False

    def on_input_submitted(self) -> None:
        # Textual calls this one also when a subclass has its own, so that one goes in submitted
        self.submitted()

    def submitted(self) -> None:
        """What enter does in a field of one line."""
        self.action_save()

    def say(self, text: str, style: str = "$foreground 60%") -> None:
        message = self.query_one(".message", Status)
        message.say(text, style)
        if text:
            # It is under the fields, which can be more than what fits in the window
            self.call_after_refresh(message.scroll_visible, animate=False)

    def wait(self, text: str) -> None:
        """Say what is going on, until the next ``say``."""
        message = self.query_one(".message", Status)
        message.wait(text)
        self.call_after_refresh(message.scroll_visible, animate=False)

    def action_leave(self) -> None:
        def leave(sure: bool | None) -> None:
            if sure:
                self.dismiss(False)

        if self.changed:
            self.app.push_screen(
                Question("Leave", "What you wrote here is not saved.", "Leave without saving", True), leave
            )
        else:
            self.dismiss(False)

    def action_save(self) -> None:
        # Twice the same request would do some things twice
        if not self.saving:
            self.run_worker(self._save(), group="save")

    async def _save(self) -> None:
        self.saving = True
        try:
            if not await self.is_sure():
                return
            self.wait(self.DOING)
            await self.save()
        except LoginEnded:
            # What is written here stays, so that nobody has to write it again
            self.say("Your login ran out, so this is not saved yet. Log in and save it again.", "$text-warning")
            self.app.push_screen(LoginScreen())
        except (ServerProblem, ValueError) as problem:
            self.say(str(problem), "$text-error")
        else:
            self.dismiss(True)
        finally:
            self.saving = False

    async def is_sure(self) -> bool:
        """For what needs another question before it is sent."""
        return True

    async def save(self) -> None:
        """Send it. A ValueError says what is wrong with what was written."""


class Writing(Editor):
    """A text to go with something."""

    def __init__(self, title: str, hint: str, send: Callable[[str], Awaitable[None]], optional: bool = False):
        super().__init__(title, hint)
        self.send = send
        self.optional = optional

    def compose_fields(self) -> ComposeResult:
        yield TextArea(classes="box")

    @property
    def changed(self) -> bool:
        return bool(self.query_one(TextArea).text.strip())

    async def save(self) -> None:
        text = self.query_one(TextArea).text.strip()
        if not text and not self.optional:
            raise ValueError("Write something first.")
        await self.send(text)


class Finder(ModalScreen[DSpaceObject | None]):
    """One of the objects that the server finds, for when there can be many."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]
    # Long enough to type a word without asking on the way
    PAUSE = 0.3

    def __init__(
        self,
        title: str,
        placeholder: str,
        find: Callable[[str], Awaitable[list[DSpaceObject]]],
        label: Callable[[DSpaceObject], Content],
    ):
        super().__init__()
        self.title_text = title
        self.placeholder = placeholder
        self.find = find
        self.label = label
        self.found: list[DSpaceObject] = []
        self.timer: Timer | None = None

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = Content(self.title_text)
            yield Input(placeholder=self.placeholder, classes="box")
            yield ServerList(classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.begin()

    def begin(self) -> None:
        """What is there before the person writes."""
        self.load()

    @property
    def words(self) -> str:
        return self.query_one(Input).value.strip()

    def load(self) -> None:
        self.run_worker(self._load(), exclusive=True)

    async def _load(self) -> None:
        widget = self.query_one(ServerList)
        if not self.found:
            widget.say("Loading…")
        try:
            self.found = await self.app.ask(self.find, self.words)
        except ServerProblem as problem:
            self.found = []
            widget.say(str(problem), "$text-error")
            return
        if not self.found:
            widget.say("Nothing here with this name.")
            return
        widget.sentence = None
        widget.set_options(self.label(obj) for obj in self.found)
        widget.highlighted = 0

    def on_input_changed(self) -> None:
        self.typed()

    def on_input_submitted(self) -> None:
        self.entered()

    def typed(self) -> None:
        """What happens while the person writes."""
        if self.timer:
            self.timer.stop()
        self.timer = self.set_timer(self.PAUSE, self.load)

    def entered(self) -> None:
        self.query_one(ServerList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if self.found:
            self.dismiss(self.found[event.option_index])


class FileTree(DirectoryTree):
    """The folders of this computer, without what programs hide."""

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [path for path in paths if not path.name.startswith(".")]


class FileChooser(ModalScreen[Path | None]):
    """A file of this computer."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]

    def __init__(self, title: str = "Add a file", hint: str = ""):
        super().__init__()
        self.title_text = title
        self.hint = hint

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = Content(self.title_text)
            if self.hint:
                yield Static(self.hint, classes="note", markup=False)
            yield Input(placeholder="Its path, or choose it below", classes="box")
            yield FileTree(Path.home(), classes="box")
            yield Status(classes="message")
        yield Footer()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if not event.value.strip():
            return
        path = Path(event.value.strip()).expanduser()
        if path.is_dir():
            tree = self.query_one(DirectoryTree)
            tree.path = path
            tree.focus()
        elif path.is_file():
            self.dismiss(path)
        else:
            self.query_one(".message", Status).say("There is no such file on this computer.", "$text-error")

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        self.dismiss(event.path)


@dataclass(frozen=True)
class Box:
    """One of the things that a form asks for."""

    label: str
    value: str | bool = ""
    # What can be chosen, with how it reads
    options: dict[str, str] | None = None
    hint: str = ""
    required: bool = False
    # The path of a file of this computer
    is_file: bool = False
    # Nobody should read it from the screen
    is_secret: bool = False


class Form(Editor):
    """A few things to fill in at once. What the server answered is in ``saved``."""

    BINDINGS = [Binding("ctrl+o", "browse", "Choose a file", priority=True)]

    def __init__(
        self, title: str, boxes: dict[str, Box], send: Callable[[dict[str, Any]], Awaitable[Any]], hint: str = ""
    ):
        super().__init__(title, hint)
        self.boxes = boxes
        self.send = send
        self.saved: Any = None

    def compose_fields(self) -> ComposeResult:
        for name, box in self.boxes.items():
            choices = {True: "Yes", False: "No"} if isinstance(box.value, bool) else box.options
            if choices:
                options = [(Content(label), value) for value, label in choices.items()]
                widget = Select(options, allow_blank=False, value=box.value, id=name, classes="box")
            else:
                hint = "Its path, or press ctrl+o to choose it" if box.is_file else box.hint
                widget = Input(
                    box.value,
                    placeholder=hint,
                    id=name,
                    classes="box",
                    select_on_focus=False,
                    password=box.is_secret,
                )
            widget.border_title = Content(box.label)
            yield widget

    def on_mount(self) -> None:
        self.start = self.written

    @property
    def asks_file(self) -> bool:
        """Whether the cursor is where the path of a file goes."""
        box = self.boxes.get(self.focused.id) if self.focused and self.focused.id else None
        return box is not None and box.is_file

    def on_descendant_focus(self) -> None:
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return self.asks_file if action == "browse" else super().check_action(action, parameters)

    def action_browse(self) -> None:
        widget = self.focused

        def chosen(path: Path | None) -> None:
            if path:
                widget.value = str(path)

        self.app.push_screen(FileChooser(), chosen)

    @property
    def written(self) -> dict[str, Any]:
        found = {name: self.query_one(f"#{name}").value for name in self.boxes}
        # The spaces of a password are part of it
        return {
            name: value.strip() if isinstance(value, str) and not self.boxes[name].is_secret else value
            for name, value in found.items()
        }

    @property
    def changed(self) -> bool:
        return self.written != self.start

    def submitted(self) -> None:
        # Enter goes to the next one, and saves in the last
        if self.focused is self.query_one(f"#{list(self.boxes)[-1]}"):
            self.action_save()
        else:
            self.focus_next()

    async def save(self) -> None:
        written = self.written
        for name, box in self.boxes.items():
            if box.required and not written[name]:
                self.query_one(f"#{name}").focus()
                raise ValueError(f"{box.label} is missing.")
            if box.is_file:
                # An empty one is a file that nobody chose
                path = Path(written[name]).expanduser() if written[name] else None
                if path and not path.is_file():
                    self.query_one(f"#{name}").focus()
                    raise ValueError("There is no such file on this computer.")
                written[name] = path
        self.saved = await self.app.change(self.send, written)
