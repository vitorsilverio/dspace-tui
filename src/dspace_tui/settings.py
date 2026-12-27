"""What the app remembers: the servers, the bookmarks and the theme. Never a password or a token."""

import json
import os
import shutil
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import Any

from dspace import DSpaceObject
from platformdirs import user_config_path

from dspace_tui import objects

DEFAULT_THEME = "dspace"


@dataclass(frozen=True)
class Bookmark:
    """A place that the person wants to come back to. ``bookmarks.py`` knows the kinds, and how to open each one."""

    name: str
    kind: str
    # What finds it again, as it is in the file
    where: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def read(cls, data: Any) -> "Bookmark":
        """One from the file. It raises an exception when this isn't one."""
        where = dict(data)
        name, kind = where.pop("name"), where.pop("kind")
        if not isinstance(name, str) or not isinstance(kind, str):
            raise TypeError
        return cls(name, kind, where)

    @property
    def data(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind, **self.where}

    def is_same_as(self, other: "Bookmark") -> bool:
        """Whether both lead to the same place, whatever their names."""
        return (self.kind, self.where) == (other.kind, other.where)


def place_of(one: DSpaceObject) -> dict[str, str]:
    """A community or collection that a search is in, as a bookmark has it."""
    return {"id": one.uuid, "name": objects.title(one)}


@dataclass
class Settings:
    """The settings of the person, kept in a file that they can copy to another computer or change by hand."""

    # The name of each server by its address, with the last one used first
    servers: dict[str, str] = field(default_factory=dict)
    # The names that the person gave to some of them
    names: dict[str, str] = field(default_factory=dict)
    # By the address of the server
    bookmarks: dict[str, list[Bookmark]] = field(default_factory=dict)
    theme: str = DEFAULT_THEME
    # Whether the file had something that can't be read. A copy of it stays beside the file
    had_mistake: bool = False

    @staticmethod
    def path() -> Path:
        return user_config_path("dspace-tui", appauthor=False) / "settings.json"

    @classmethod
    def copy_path(cls) -> Path:
        """Where the file goes when it has a mistake, so that nothing in it is lost with the next change."""
        return cls.path().with_name("settings-with-a-mistake.json")

    @classmethod
    def load(cls) -> "Settings":
        settings = cls()
        try:
            # Some editors of Windows put a mark at the start
            text = cls.path().read_text(encoding="utf-8-sig")
        except OSError:
            # There is no file yet
            return settings
        except ValueError:
            settings.keep_copy()
            return settings
        try:
            data = json.loads(text)
            parts = {"servers": dict, "names": dict, "bookmarks": dict, "theme": str}
            wrong = not isinstance(data, dict)
            data = {} if wrong else data
            wrong = wrong or any(name in data and not isinstance(data[name], kind) for name, kind in parts.items())
            data = {name: value for name, value in data.items() if isinstance(value, parts.get(name, ()))}
        except (ValueError, RecursionError):
            wrong, data = True, {}
        settings.servers = {address: str(name) for address, name in data.get("servers", {}).items()}
        settings.names = {address: str(name) for address, name in data.get("names", {}).items()}
        settings.theme = data.get("theme", DEFAULT_THEME)
        for address, some in data.get("bookmarks", {}).items():
            good = []
            for one in some if isinstance(some, list) else [None]:
                try:
                    good.append(Bookmark.read(one))
                except (KeyError, TypeError, ValueError):
                    wrong = True
            settings.bookmarks[address] = good
        if wrong:
            settings.keep_copy()
        return settings

    def keep_copy(self) -> None:
        self.had_mistake = True
        with suppress(OSError):
            shutil.copyfile(self.path(), self.copy_path())

    @property
    def data(self) -> dict[str, Any]:
        """What goes in the file. What is empty stays out."""
        bookmarks = {address: [one.data for one in some] for address, some in self.bookmarks.items() if some}
        found = {"servers": self.servers, "theme": self.theme}
        found |= {"names": self.names} if self.names else {}
        return found | ({"bookmarks": bookmarks} if bookmarks else {})

    def save(self) -> bool:
        """Write the file. The answer is whether it worked, because some places don't let the app write."""
        # Through a link, for who keeps their settings somewhere else
        path = self.path().resolve()
        # The new one takes the place of the old one only when it is complete
        new = path.with_name(f"{path.name}.{os.getpid()}")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            new.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            new.replace(path)
        except OSError:
            with suppress(OSError):
                new.unlink()
            return False
        return True

    def change(self, function: Callable[[], None]) -> bool:
        """Change the servers or the bookmarks, starting from what is in the file now.

        Another window of the app can have changed them, or the person by hand.
        """
        if self.path().exists():
            now = self.load()
            if not now.had_mistake:
                self.servers, self.names, self.bookmarks = now.servers, now.names, now.bookmarks
        function()
        return self.save()

    # The servers

    def remember(self, address: str, name: str) -> None:
        """Put a server at the top of the list."""

        def put() -> None:
            self.servers = {address: name} | {a: n for a, n in self.servers.items() if a != address}

        self.change(put)

    def name_of(self, address: str) -> str:
        return self.names.get(address) or self.servers.get(address) or address

    def rename(self, address: str, name: str) -> bool:
        """Give a server another name. Without one, it has its own again."""

        def put() -> None:
            self.names.pop(address, None)
            if name and name != self.servers.get(address):
                self.names[address] = name

        return self.change(put)

    def forget(self, address: str) -> None:
        def take_out() -> None:
            for part in (self.servers, self.names, self.bookmarks):
                part.pop(address, None)

        self.change(take_out)

    # The bookmarks

    def of(self, address: str) -> list[Bookmark]:
        return self.bookmarks.get(address, [])

    def keep(self, address: str, bookmark: Bookmark) -> bool:
        """Add a bookmark, or give another name to the one that leads to the same place."""

        def put() -> None:
            some = self.bookmarks.setdefault(address, [])
            places = [place for place, one in enumerate(some) if one.is_same_as(bookmark)]
            if places:
                some[places[0]] = bookmark
            else:
                some.append(bookmark)

        return self.change(put)

    def drop(self, address: str, bookmark: Bookmark) -> bool:
        def take_out() -> None:
            self.bookmarks[address] = [one for one in self.of(address) if not one.is_same_as(bookmark)]

        return self.change(take_out)
