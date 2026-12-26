"""What can be wrong in the metadata of an item, and what each value should be. Nothing here asks the server."""

import html
import re
import unicodedata
from collections.abc import Callable
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

from dspace import DSpaceObject
from dspace import Metadata

# Written by DSpace, which has its own ways of writing in them
OF_THE_SERVER = re.compile(r"dspace\.|dc\.description\.provenance|dc\.date\.(accessioned|available|updated)|relation\.")
DATE = re.compile(r"(\d{4})(?:-(\d\d)(?:-(\d\d)(?:T[\d:.]+Z?)?)?)?")
# Before this there are more mistakes, such as 0202, than old books
FIRST_YEAR = 1000


@dataclass(frozen=True)
class Problem:
    """A value that needs some care."""

    item: DSpaceObject
    field: str
    place: int
    old: Metadata
    # What it should be. None is to remove it, and a problem without a suggestion only says what is wrong
    new: str | None = None
    suggests: bool = True

    @property
    def uuid(self) -> str:
        """What tells it from the others that the same check found."""
        return f"{self.item.uuid} {self.field} {self.place}"


def is_virtual(value: Metadata) -> bool:
    """Whether it comes from an item that is related to this one."""
    return (value.authority or "").startswith("virtual::")


# Each check gets a field and one of its values, and says what the value should be. The same value is fine, and None
# is wrong without a suggestion


def tidy(field: str, text: str) -> str:
    """Without what nobody sees: spaces at the ends, more than one between words, and invisible characters."""
    # Control characters and marks such as the zero width space. A soft hyphen comes from copying a PDF
    seen = "".join(char for char in text if char in "\n\t" or unicodedata.category(char) not in ("Cc", "Cf"))
    lines = (re.sub(r"[^\S\n]+", " ", line).strip() for line in seen.split("\n"))
    # The paragraphs of an abstract stay
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def with_accents(field: str, text: str) -> str:
    """Repair what was read in the wrong encoding, such as CiÃªncia."""
    if not re.search(r"[ÃÂâ][\u0080-\u00bf\u0152-\u2122]", text):
        return text
    for encoding in ("cp1252", "latin-1"):
        try:
            return text.encode(encoding).decode("utf-8")
        except UnicodeError:
            continue
    return text


def without_codes(field: str, text: str) -> str:
    """The characters in the place of their codes in HTML, such as &amp;."""
    return re.sub(r"&(?:#\d+|#x[\da-fA-F]+|[a-zA-Z]+\d*);", lambda code: html.unescape(code[0]), text)


def right_date(field: str, text: str) -> str | None:
    if not field.startswith("dc.date."):
        return text
    if is_date(text):
        return text
    bare = text.strip(" []().,;?©cC")
    if is_date(bare):
        return bare
    if found := re.fullmatch(r"(\d{4})[/.-](\d\d?)(?:[/.-](\d\d?))?", bare):
        year, month, day = found.groups()
    elif found := re.fullmatch(r"(?:(\d\d?)[/.-])?(\d\d?)[/.-](\d{4})", bare):
        day, month, year = found.groups()
        # 03/04 is a day of March or of April, depending on the country
        if day and int(month) <= 12 and int(day) <= 12 and day != month:
            return None
        if int(month) > 12:
            day, month = month, day
    else:
        return None
    written = "-".join([year, *(part.zfill(2) for part in (month, day) if part)])
    return written if is_date(written) else None


def is_date(text: str) -> bool:
    """Whether DSpace understands it, and it can be true."""
    if not (found := DATE.fullmatch(text)):
        return False
    year, month, day = (int(part) if part else None for part in found.groups())
    try:
        date(year, month or 1, day or 1)
    except ValueError:
        return False
    # Some publications come out with the date of the next year
    return FIRST_YEAR <= year <= date.today().year + 1


def right_doi(field: str, text: str) -> str | None:
    if field != "dc.identifier.doi":
        return text
    found = re.fullmatch(
        r"(?:doi:\s*|https?://(?:dx\.|www\.)?doi\.org/|(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S+)", text, re.I
    )
    if not found:
        return None
    # The two ways that people write it on purpose
    return text if text in (found[1], f"https://doi.org/{found[1]}") else f"https://doi.org/{found[1]}"


def right_issn(field: str, text: str) -> str | None:
    if field not in ("dc.identifier.issn", "creativeworkseries.issn"):
        return text
    found = re.fullmatch(r"(?:e-?|p-?)?(?:issn)?[:\s]*(\d{4})\s*[-‐‑–]?\s*(\d{3}[\dx])", text, re.I)
    if not found:
        return None
    number = (found[1] + found[2]).upper()
    total = sum((8 - place) * (10 if char == "X" else int(char)) for place, char in enumerate(number))
    return f"{number[:4]}-{number[4:]}" if total % 11 == 0 else None


def right_isbn(field: str, text: str) -> str | None:
    """Only whether it can be true. The hyphens are in places that depend on the country."""
    if field != "dc.identifier.isbn":
        return text
    number = re.sub(r"[-‐‑–\s]", "", text).upper()
    if re.fullmatch(r"97[89]\d{10}", number):
        total = sum(int(char) * (3 if place % 2 else 1) for place, char in enumerate(number))
        return text if total % 10 == 0 else None
    if re.fullmatch(r"\d{9}[\dX]", number):
        total = sum((10 - place) * (10 if char == "X" else int(char)) for place, char in enumerate(number))
        return text if total % 11 == 0 else None
    return None


@dataclass(frozen=True)
class Check:
    """Something to look for in each value."""

    name: str
    about: str
    right: Callable[[str, str], str | None]


CHECKS = [
    Check(
        "Extra spaces and invisible characters",
        "They come from copies of a PDF or of a web page, and make two values that look the same be different.",
        tidy,
    ),
    Check(
        "Broken accents", "What was read in the wrong encoding, such as CiÃªncia in the place of Ciência.", with_accents
    ),
    Check("Codes of HTML", "Such as &amp; in the place of &, which readers see as it is.", without_codes),
    Check(
        "Dates that are wrong",
        "DSpace only understands 2026, 2026-05 and 2026-05-31. The others are out of the dates in the search, and a "
        "year such as 0202 spoils them for the whole repository. A day such as 03/04 has no suggestion, because it can "
        "be of March or of April.",
        right_date,
    ),
    Check("DOIs that lead nowhere", "A DOI starts with 10. and goes after https://doi.org/ to be a link.", right_doi),
    Check(
        "ISSNs that can't be true",
        "The last digit of an ISSN comes from the others, so it shows a mistake.",
        right_issn,
    ),
    Check(
        "ISBNs that can't be true",
        "The last digit of an ISBN comes from the others, so it shows a mistake.",
        right_isbn,
    ),
]
REPEATED = "Repeated values"
EMPTY = "Empty values"
ABOUT = {check.name: check.about for check in CHECKS} | {
    REPEATED: "The same value twice in a field. The first one stays.",
    EMPTY: "Fields that are there with nothing in them.",
}


def find_problems(item: DSpaceObject) -> Iterator[tuple[str, Problem]]:
    """What is wrong in an item, with the name of what found it."""
    for field, values in (item.metadata or {}).items():
        if OF_THE_SERVER.match(field):
            continue
        seen: set[tuple[str, str | None, str | None]] = set()
        for place, value in enumerate(values):
            if is_virtual(value):
                continue
            text = value.value or ""
            if not tidy(field, text):
                yield EMPTY, Problem(item, field, place, value)
                continue
            key = text, value.language, value.authority
            if key in seen:
                yield REPEATED, Problem(item, field, place, value)
                continue
            seen.add(key)
            for check in CHECKS:
                right = check.right(field, text)
                if right is None:
                    yield check.name, Problem(item, field, place, value, suggests=False)
                elif right != text:
                    yield check.name, Problem(item, field, place, value, right)
