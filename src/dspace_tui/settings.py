"""What the app remembers: the servers and the theme. Never a password or a token."""

import json
from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path

from platformdirs import user_config_path

DEFAULT_THEME = "dspace"


@dataclass
class Settings:
    """The settings of the person, kept in a file."""

    # The name of each server by its address, with the last one used first
    servers: dict[str, str] = field(default_factory=dict)
    theme: str = DEFAULT_THEME
    # What the old address of a repeated item shows, page or withdrawn, and what the page says
    old_address: str = "page"
    note: str = ""

    @staticmethod
    def path() -> Path:
        return user_config_path("dspace-tui", appauthor=False) / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(cls.path().read_text(encoding="utf-8"))
            servers = {str(address): str(name) for address, name in data["servers"].items()}
            old_address = "withdrawn" if data.get("old_address") == "withdrawn" else "page"
            return cls(servers, str(data["theme"]), old_address, str(data.get("note", "")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # There is no file yet, or it was edited by hand and has a mistake
            return cls()

    def save(self) -> None:
        try:
            self.path().parent.mkdir(parents=True, exist_ok=True)
            self.path().write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            # Remembering is only a convenience, for example in a container that can't write
            pass

    def remember(self, address: str, name: str) -> None:
        """Put a server at the top of the list."""
        self.servers = {address: name} | {a: n for a, n in self.servers.items() if a != address}
        self.save()

    def forget(self, address: str) -> None:
        self.servers.pop(address, None)
        self.save()
