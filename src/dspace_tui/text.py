"""Text that comes from a server."""

import unicodedata


def clean(text: str | None) -> str:
    """Take out the control characters, so that nothing in a repository can send commands to the terminal."""
    return "".join(char for char in text or "" if char in "\n\t" or unicodedata.category(char) != "Cc")
