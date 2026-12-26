"""The lists of the administration: what each of them has to say about itself."""

from collections.abc import Callable
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from dspace import AsyncDSpaceClient

from dspace_tui.dialogs import Form
from dspace_tui.session import Session
from dspace_tui.widgets import ServerScreen


@dataclass(frozen=True)
class Record:
    """A line of a list of the administration."""

    # An object of the server, whatever it is
    obj: Any
    title: str
    about: str
    # At the right side
    note: str = ""
    # Why the server would not delete it
    stays: str = ""
    note_style: str = "$text-secondary"

    @property
    def uuid(self) -> str:
        """What tells it from the others."""
        return f"{type(self.obj).__name__} {self.obj.id}"


class Section:
    """Something to administer."""

    name = ""
    one = ""
    hint = "Type to find one"
    # What is lost with one of them
    lost = ""
    # Whether the person can create and delete them
    creates = True
    deletes = True
    # Which ones go together in the menu
    group = "people"
    # Whether some servers don't have it, so that ``available`` has to ask
    optional = False

    def may(self, session: Session) -> bool:
        return "administratorOf" in session.may

    async def available(self, client: AsyncDSpaceClient) -> bool:
        """Whether the server has it, for what depends on its version or on how it is set up."""
        return True

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        """A page of what has the text, and how many there are."""
        raise NotImplementedError

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        """To change one, or to create it."""
        raise NotImplementedError

    def screen(self, record: Record, tab: str) -> ServerScreen | None:
        """For the ones with a screen of their own, instead of only a form."""
        return None

    def add(self, screen: ServerScreen, done: Callable[[Any], None]) -> None:
        """Create one. What was created goes to ``done``."""
        form = self.form(screen.client, None)
        screen.app.push_screen(form, lambda saved: done(form.saved) if saved else None)

    def moves_on(self, records: Sequence[Record]) -> bool:
        """Whether some of them change by themselves, so the list has to load again."""
        return False

    async def delete(self, client: AsyncDSpaceClient, obj: Any) -> None:
        raise NotImplementedError


def pick(records: Sequence[Record], text: str, page: int, size: int) -> tuple[list[Record], int]:
    """A page of what has the text, for the lists that the server can't search."""
    text = text.lower()
    found = [one for one in records if text in f"{one.title} {one.about} {one.note}".lower()]
    return found[page * size : (page + 1) * size], len(found)
