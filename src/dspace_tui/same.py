"""Finding items that may be the same one, from what they say. Nothing here asks the server."""

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from dspace import DSpaceObject
from platformdirs import user_data_path

from dspace_tui import objects

# Where a DOI can be, besides its own field
IDENTIFIERS = ("dc.identifier.doi", "dc.identifier.uri", "dc.identifier.other", "dc.identifier", "dc.identifier.url")
AUTHORS = ("dc.contributor.author", "dc.creator", "dc.contributor.editor")
DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>]+")


@dataclass(frozen=True)
class Sketch:
    """The little of an item that says whether another one is the same, to keep for all of them."""

    uuid: str
    title: str
    added: str
    handle: str
    kind: str
    # Without what changes from one way of writing it to another
    words: str
    year: str
    author: str
    dois: frozenset[str]


@dataclass(frozen=True)
class Group:
    """Items that may be the same."""

    items: tuple[Sketch, ...]
    why: str

    @property
    def uuid(self) -> str:
        return " ".join(item.uuid for item in self.items)

    @property
    def title(self) -> str:
        return self.items[0].title


def plain_words(text: str) -> str:
    """A text without accents, capitals and punctuation, so that the ways of writing the same are the same."""
    letters = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"\w+", "".join(char for char in letters if not unicodedata.combining(char))))


def dois_of(item: DSpaceObject) -> Iterator[str]:
    for field in IDENTIFIERS:
        for text in objects.values(item, field):
            # A number such as 10.1234/5 in another field can be anything
            if (found := DOI.search(text)) and (field == "dc.identifier.doi" or "doi" in text.lower()):
                yield found[0].lower().rstrip(".,;)")


def sketch(item: DSpaceObject) -> Sketch:
    # The last name, which is the same with the whole first name or only its initial
    author = plain_words(objects.first(item, *AUTHORS).partition(",")[0])
    year = re.search(r"\d{4}", objects.first(item, "dc.date.issued"))
    return Sketch(
        item.uuid,
        objects.title(item),
        objects.added(item),
        item.handle or "",
        objects.kind(item),
        plain_words(objects.first(item, "dc.title")),
        year[0] if year else "",
        author,
        frozenset(dois_of(item)),
    )


def find_groups(sketches: Iterable[Sketch], different: Iterable[frozenset[str]] = ()) -> list[Group]:
    """The items that may be the same, the largest groups first.

    ``different`` has the pairs that a person already said that are not.
    """
    different = set(different)
    sketches = {one.uuid: one for one in sketches}
    leaders = {uuid: uuid for uuid in sketches}
    reasons: dict[str, set[str]] = defaultdict(set)

    def leader(uuid: str) -> str:
        while leaders[uuid] != uuid:
            leaders[uuid] = uuid = leaders[leaders[uuid]]
        return uuid

    def join(one: Sketch, other: Sketch, why: str) -> None:
        if one.kind != other.kind or frozenset((one.uuid, other.uuid)) in different:
            return
        first, second = leader(one.uuid), leader(other.uuid)
        reasons[first] |= reasons.pop(second, set()) | {why} if first != second else {why}
        leaders[second] = first

    by_doi: dict[str, list[Sketch]] = defaultdict(list)
    by_words: dict[str, list[Sketch]] = defaultdict(list)
    for one in sketches.values():
        for doi in one.dois:
            by_doi[doi].append(one)
        if one.words:
            by_words[one.words].append(one)
    for doi, found in by_doi.items():
        for pair in combinations(found, 2):
            join(*pair, f"The same DOI, {doi}")
    for found in by_words.values():
        for one, other in combinations(found, 2):
            if may_be_same(one, other):
                join(one, other, "The same title, author and year")

    groups: dict[str, list[Sketch]] = defaultdict(list)
    for uuid, one in sketches.items():
        groups[leader(uuid)].append(one)
    found = [
        Group(tuple(sorted(some, key=lambda one: (one.added, one.uuid))), ". ".join(sorted(reasons[first])))
        for first, some in groups.items()
        if len(some) > 1
    ]
    return sorted(found, key=lambda group: (-len(group.items), group.title.lower()))


def may_be_same(one: Sketch, other: Sketch) -> bool:
    """For two items with the same title. What only one of them says is no reason to be different."""
    if one.dois and other.dois and not one.dois & other.dois:
        return False
    same_year = not one.year or not other.year or one.year == other.year
    same_author = not one.author or not other.author or one.author == other.author
    # A title alone, such as Editorial, says nothing
    says_more = (one.year and one.year == other.year) or (one.author and one.author == other.author)
    return bool(same_year and same_author and says_more)


class Different:
    """The pairs of items that the person said that are not the same, in a file on this computer."""

    def __init__(self, server: str):
        self.server = server
        self.pairs = {frozenset(pair) for pair in self.read().get(server, [])}

    @staticmethod
    def path() -> Path:
        return user_data_path("dspace-tui", appauthor=False) / "different-items.json"

    @classmethod
    def read(cls) -> dict[str, list[list[str]]]:
        try:
            found = json.loads(cls.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}

    def add(self, group: Group) -> None:
        self.pairs |= {frozenset((one.uuid, other.uuid)) for one, other in combinations(group.items, 2)}
        self.save()

    def remove(self, group: Group) -> None:
        self.pairs -= {frozenset((one.uuid, other.uuid)) for one, other in combinations(group.items, 2)}
        self.save()

    def save(self) -> None:
        everything = self.read() | {self.server: sorted(sorted(pair) for pair in self.pairs)}
        self.path().parent.mkdir(parents=True, exist_ok=True)
        self.path().write_text(json.dumps(everything, indent=1), encoding="utf-8")
