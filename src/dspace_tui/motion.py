"""What moves while the server is thinking, and when its answer arrives.

TEXTUAL_ANIMATIONS=none in the environment turns all of it off, and the app says the same without it.
"""

from functools import lru_cache
from time import monotonic

from rich.segment import Segment
from rich.style import Style
from textual.color import Color
from textual.color import Gradient
from textual.content import Content
from textual.geometry import Region
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Static

from dspace_tui.connection import Upload

# Seconds. Enough to look smooth, and little for a slow connection to another computer
FRAME = 1 / 15
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def moves(widget: Widget) -> bool:
    """Whether the person wants things to move."""
    return widget.app.animation_level != "none"


def gradient(widget: Widget) -> Gradient:
    """From one color of the theme to another, for everything that is a measure or a light."""
    colors = widget.app.theme_variables
    return between(colors["secondary"], colors["primary"])


@lru_cache(8)
def between(first: str, last: str) -> Gradient:
    return Gradient.from_colors(Color.parse(first), Color.parse(last))


def spinner() -> str:
    """What the spinner looks like now. All of them turn together."""
    return SPINNER[int(monotonic() * 12) % len(SPINNER)]


def glow(place: float, light: float, tail: float) -> float:
    """How much of a light that goes to the right falls on a place, with a long tail and a short front."""
    distance = light - place
    return max(1 - distance / tail, 0) if distance >= 0 else max(1 + distance / 2, 0)


def lit(text: str, light: float, tail: float, dark: Color, colors: Gradient) -> Content:
    """A text with a light that passes over it."""
    last = max(len(text) - 1, 1)
    cells = [
        (character, dark.blend(colors.get_color(place / last), glow(place, light, tail)).hex6)
        for place, character in enumerate(text)
    ]
    return Content.assemble(*cells)


@lru_cache(2048)
def shade(dark: Color, color: Color, level: int, background: Color) -> Style:
    """One of eight steps from dark to a color, on the background."""
    return Style(color=dark.blend(color, level / 8 * 0.6).rich_color, bgcolor=background.rich_color)


class Skeleton(Widget):
    """The shape of a list, with a light that passes over it, in the place of what never loaded before."""

    # How much of the width each line takes. Every third line is empty
    LINES = ((0.62, 0.34), (0.48, 0.41), (0.71, 0.27), (0.55, 0.38), (0.66, 0.22))
    # Seconds for the light to pass
    TURN = 1.4

    def __init__(self) -> None:
        # It covers the border too, so it has the same
        super().__init__(classes="box")

    def on_mount(self) -> None:
        self.set_class(self.parent.has_class("box"), "box")
        self.border_title = self.parent._border_title
        if moves(self):
            self.auto_refresh = FRAME

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        background = self.background_colors[1]
        group, line = divmod(y, 3)
        blank = Style(bgcolor=background.rich_color)
        if line == 2:
            return Strip.blank(width, blank)
        length = max(round(self.LINES[group % len(self.LINES)][line] * width), 1)
        dark = background.blend(Color.parse(self.app.theme_variables["foreground"]), 0.13 if line == 0 else 0.07)
        tail = width / 3
        # A bit later in each line, so that the light leans
        way = width + tail + self.size.height
        light = monotonic() % self.TURN / self.TURN * way - y if moves(self) else -way
        # Most of the line is dark, and two cells at a time look the same as one
        first, last = max(int(light - tail) // 2 * 2, 0), min(int(light) + 2, length)
        segments = [Segment("▄" * min(first, length), shade(dark, dark, 0, background))]
        for place in range(first, last, 2):
            color = gradient(self).get_color(place / width)
            level = round(glow(place, light, tail) * 8)
            segments.append(Segment("▄" * min(2, last - place), shade(dark, color, level, background)))
        segments.append(Segment("▄" * (length - max(first, last)), shade(dark, dark, 0, background)))
        return Strip(segments, length).extend_cell_length(width, blank)


class Sweep:
    """A light that goes along the top of a box while what is in it is asked for again."""

    # Seconds to go from one side to the other
    TURN = 0.9

    def __init__(self, widget: Widget):
        self.widget = widget
        self.began = 0.0
        self.is_ending = False
        self.is_moving = False
        # The title of the box, and what is in its place
        self.title: Content | None = None
        self.shown: Content | None = None
        self.timer = widget.set_interval(FRAME, self.step, pause=True)

    def start(self) -> None:
        self.is_ending = False
        if not self.is_moving:
            self.is_moving = True
            self.began = monotonic()
            self.timer.resume()

    def stop(self) -> None:
        """The light goes on to the other side, so that a quick answer can be seen too."""
        self.is_ending = True

    def step(self) -> None:
        # The title can change on the way
        if self.widget._border_title is not self.shown or self.shown is None:
            self.title = self.widget._border_title or Content("")
        part = (monotonic() - self.began) / self.TURN
        if part >= 1 and self.is_ending:
            self.is_moving = False
            self.timer.pause()
            self.draw(self.title)
            self.shown = None
            return
        self.shown = self.with_light(part % 1)
        self.draw(self.shown)

    def draw(self, title: Content) -> None:
        # Setting border_title draws the whole widget again, and only its first line changes
        self.widget._border_title = title
        line = Region(0, 0, self.widget.outer_size.width, 1)
        # It counts from what is inside the border
        self.widget.refresh(line.translate(-self.widget.content_offset))

    def with_light(self, part: float) -> Content:
        kind, color = self.widget.styles.border_top
        # The corners and the spaces around a title take six
        room = self.widget.outer_size.width - self.title.cell_length - 7
        if not kind or room < 1:
            return self.title
        tail = max(room / 3, 6)
        dark = self.widget.background_colors[0] + color
        light = part * (room + tail)
        text = "".join("━" if glow(place, light, tail) > 0.2 else "─" for place in range(room))
        line = lit(text, light, tail, dark, gradient(self.widget))
        return Content.assemble(self.title, " ", line) if self.title.cell_length else line


def meter(widget: Widget, part: float, width: int, is_moving: bool = False) -> Content:
    """A line of small squares, as in btop. When it moves, a light passes over what is done."""
    # Something is always there for what is more than zero
    filled = max(round(part * width), 1) if part > 0 else 0
    colors = gradient(widget)
    light = monotonic() * 12 % (width + 6) if is_moving and moves(widget) else -width
    white = Color.parse(widget.app.theme_variables["foreground"])
    squares = []
    for place in range(filled):
        color = colors.get_color(place / max(width - 1, 1)).blend(white, glow(place, light, 4) * 0.8)
        squares.append(("■", color.hex6))
    return Content.assemble(*squares, ("■" * (width - filled), "$foreground 15%"))


def uploading(widget: Widget, file: Upload) -> Content:
    """How far an upload is."""
    return Content.assemble(
        f"Uploading {file.path.name}  ", meter(widget, file.part, 10, is_moving=True), f" {file.part:.0%}"
    )


def refreshing(widget: Widget, is_on: bool) -> None:
    """Show that something is asked for again, while what was there stays."""
    if not moves(widget):
        return
    if not hasattr(widget, "sweep"):
        widget.sweep = Sweep(widget)
    if is_on:
        widget.sweep.start()
        fade(widget, 0, 0.25, duration=0.3)
    else:
        # What just arrived gets its colors little by little
        fade(widget, 0.25 if widget.sweep.is_moving else 0.7, 0, duration=0.4)
        widget.sweep.stop()


def fade(widget: Widget, before: float, after: float, duration: float) -> None:
    """Hide a part of a widget behind the color of the background."""
    # The lists of Textual keep the lines that they drew, so text-opacity would stay in some of them
    background = Color.parse(widget.app.theme_variables["background"])
    widget.styles.tint = background.with_alpha(before)
    widget.styles.animate("tint", background.with_alpha(after), duration=duration)


class Status(Static):
    """What is going on, in a sentence. Waiting has a spinner."""

    def __init__(self, **kwargs):
        super().__init__(markup=False, **kwargs)
        self.waiting = ""

    def on_mount(self) -> None:
        self.timer = self.set_interval(1 / 12, self.draw, pause=True)

    def wait(self, text: str) -> None:
        """Say what it waits for."""
        self.waiting = text
        self.draw()
        if moves(self):
            self.timer.resume()

    def say(self, text: str, style: str = "$foreground 60%") -> None:
        self.waiting = ""
        self.timer.pause()
        self.update(Content.styled(text, style))

    def draw(self) -> None:
        if not self.waiting:
            return
        turning = (f"{spinner()} ", "$primary") if moves(self) else ""
        self.update(Content.assemble(turning, (self.waiting, "$foreground 60%")))
