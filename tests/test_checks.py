from datetime import date

import pytest
from dspace import DSpaceObject
from dspace import Metadata

from dspace_tui.checks import EMPTY
from dspace_tui.checks import REPEATED
from dspace_tui.checks import find_problems
from dspace_tui.checks import right_date
from dspace_tui.checks import right_doi
from dspace_tui.checks import right_isbn
from dspace_tui.checks import right_issn
from dspace_tui.checks import tidy
from dspace_tui.checks import with_accents
from dspace_tui.checks import without_codes


@pytest.mark.parametrize(
    ("text", "right"),
    [
        (" On  light ", "On light"),
        ("On\u00a0light\u200b", "On light"),
        ("pho\u00adtons", "photons"),
        ("One.\n\nTwo.", "One.\n\nTwo."),
        ("One. \n\n\n\n Two.", "One.\n\nTwo."),
        ("São Paulo", "São Paulo"),
    ],
)
def test_spaces(text, right):
    assert tidy("dc.title", text) == right


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("CiÃªncia da informaÃ§Ã£o", "Ciência da informação"),
        ("the authorâ€™s", "the author’s"),
        # These are right
        ("AÇÃO E REAÇÃO", "AÇÃO E REAÇÃO"),
        ("Ciência", "Ciência"),
        ("CÂMARA", "CÂMARA"),
        # Mixed with something that never was in that encoding
        ("CiÃªncia 科学", "CiÃªncia 科学"),
    ],
)
def test_accents(text, right):
    assert with_accents("dc.title", text) == right


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("Black &amp; white", "Black & white"),
        ("&#233;tude", "étude"),
        ("Black & white; grey", "Black & white; grey"),
        ("&unknown; things", "&unknown; things"),
    ],
)
def test_codes(text, right):
    assert without_codes("dc.title", text) == right


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("2026", "2026"),
        ("2026-05-31", "2026-05-31"),
        ("2026-05-31T10:00:00Z", "2026-05-31T10:00:00Z"),
        ("[2019]", "2019"),
        ("c1998", "1998"),
        ("2019.", "2019"),
        ("2019/5", "2019-05"),
        ("31/05/2019", "2019-05-31"),
        ("05/31/2019", "2019-05-31"),
        ("05/2019", "2019-05"),
        ("05/05/2019", "2019-05-05"),
        # It depends on the country
        ("03/04/2019", None),
        ("0202", None),
        ("2019-13", None),
        ("2019-02-30", None),
        ("31/02/2019", None),
        ("In press", None),
        (str(date.today().year + 1), str(date.today().year + 1)),
        (str(date.today().year + 2), None),
    ],
)
def test_dates(text, right):
    assert right_date("dc.date.issued", text) == right


def test_a_check_leaves_the_other_fields():
    for right in (right_date, right_doi, right_issn, right_isbn):
        assert right("dc.title", "0202") == "0202"


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("10.1234/abc", "10.1234/abc"),
        ("https://doi.org/10.1234/abc", "https://doi.org/10.1234/abc"),
        ("http://dx.doi.org/10.1234/ABC", "https://doi.org/10.1234/ABC"),
        ("doi: 10.1234/abc", "https://doi.org/10.1234/abc"),
        ("DOI:10.1234/abc", "https://doi.org/10.1234/abc"),
        ("https://example.org/10.1234/abc", None),
        ("pending", None),
    ],
)
def test_dois(text, right):
    assert right_doi("dc.identifier.doi", text) == right


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("0378-5955", "0378-5955"),
        ("03785955", "0378-5955"),
        ("ISSN 0378-5955", "0378-5955"),
        ("2434-561x", "2434-561X"),
        ("0378-5954", None),
        ("0378", None),
    ],
)
def test_issns(text, right):
    assert right_issn("dc.identifier.issn", text) == right


@pytest.mark.parametrize(
    ("text", "is_right"),
    [
        ("978-0-306-40615-7", True),
        ("9780306406157", True),
        ("0-306-40615-2", True),
        ("080442957X", True),
        ("978-0-306-40615-8", False),
        ("0-306-40615-3", False),
        ("12", False),
    ],
)
def test_isbns(text, is_right):
    assert right_isbn("dc.identifier.isbn", text) == (text if is_right else None)


def test_finds_the_problems_of_an_item():
    related = Metadata(value=" Doe,  Jane", authority="virtual::12")
    item = DSpaceObject(
        type="item",
        uuid="item-1",
        metadata={
            "dc.title": [Metadata(value="On  light")],
            "dc.subject": [
                Metadata(value="Light"),
                Metadata(value="Light", language="en"),
                Metadata(value="Light"),
                Metadata(value=" "),
                Metadata(value=None),
            ],
            "dc.contributor.author": [related, related],
            "dc.date.issued": [Metadata(value="0202")],
            "dc.description.provenance": [Metadata(value="Made  available")],
        },
    )
    found = [(name, one.field, one.place, one.new, one.suggests) for name, one in find_problems(item)]
    assert found == [
        ("Extra spaces and invisible characters", "dc.title", 0, "On light", True),
        (REPEATED, "dc.subject", 2, None, True),
        (EMPTY, "dc.subject", 3, None, True),
        (EMPTY, "dc.subject", 4, None, True),
        ("Dates that are wrong", "dc.date.issued", 0, None, False),
    ]
