"""Fail when a release tag is not the version in pyproject.toml, such as v0.1.0 for 0.1.0."""

import sys
import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).parent.parent / "pyproject.toml"


def problem(tag: str, version: str) -> str | None:
    if tag == f"v{version}":
        return None
    return (
        f"The tag is {tag}, but pyproject.toml has version {version}, so the tag should be v{version}. "
        "Nothing was published. Delete the release and its tag, merge the version, and publish the release again."
    )


def main() -> int:
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    if found := problem(sys.argv[1], version):
        print(f"::error::{found}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
