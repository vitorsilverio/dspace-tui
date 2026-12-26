import pytest
from conftest import an_item
from dspace import DSpaceItem

from dspace_tui.same import Different
from dspace_tui.same import find_groups
from dspace_tui.same import plain_words
from dspace_tui.same import sketch


def one(number: int, title: str, author: str = "Doe, Jane", year: str = "2020", kind: str | None = None, **more: str):
    item = an_item(number, dc_title=[title], dc_date_issued=[year] if year else [])
    item["metadata"] |= {
        name.replace("_", "."): [{"value": text, "language": None, "authority": None, "confidence": -1, "place": 0}]
        for name, text in {"dc.contributor.author": author, **more}.items()
        if text
    }
    if not author:
        del item["metadata"]["dc.contributor.author"]
    return sketch(DSpaceItem(**item | {"entityType": kind}))


def groups(*sketches, different=()) -> list[list[str]]:
    return [[item.uuid for item in group.items] for group in find_groups(sketches, different)]


def test_the_same_words():
    assert plain_words("  Ciência: a  REVISÃO. ") == "ciencia a revisao"


@pytest.mark.parametrize(
    ("other", "are_same"),
    [
        (one(2, "ON LIGHT."), True),
        (one(2, "On light", "Doe, J."), True),
        (one(2, "On light", year=""), True),
        (one(2, "On light", author=""), True),
        (one(2, "On light", "Roe, Richard"), False),
        (one(2, "On light", year="2021"), False),
        # Only the title is not enough
        (one(2, "On light", author="", year=""), False),
        (one(2, "On sound"), False),
        (one(2, "On light", kind="Project"), False),
    ],
)
def test_titles(other, are_same):
    assert groups(one(1, "On light"), other) == ([["item-1", "item-2"]] if are_same else [])


def test_dois():
    first = one(1, "On light", dc_identifier_doi="https://doi.org/10.1234/ABC")
    assert groups(first, one(2, "Sobre a luz", dc_identifier_doi="10.1234/abc")) == [["item-1", "item-2"]]
    assert groups(first, one(2, "On water", dc_identifier_uri="http://dx.doi.org/10.1234/abc")) == [
        ["item-1", "item-2"]
    ]
    # The same title, in two publications
    assert groups(first, one(2, "On light", dc_identifier_doi="10.1234/other")) == []
    # A number that is no DOI
    assert groups(first, one(2, "On water", dc_identifier_other="Box 10.1234/abc")) == []


def test_three_ways_to_the_same():
    found = find_groups(
        [
            one(3, "On light", dc_identifier_doi="10.1234/abc"),
            one(1, "On light"),
            one(2, "Sobre a luz", dc_identifier_doi="10.1234/abc"),
            one(4, "On sound"),
        ]
    )
    assert [[item.uuid for item in group.items] for group in found] == [["item-1", "item-2", "item-3"]]
    assert found[0].why == "The same DOI, 10.1234/abc. The same title, author and year"


def test_what_a_person_said_that_is_different(folder):
    some = [one(1, "On light"), one(2, "On light")]
    [group] = find_groups(some)
    different = Different("https://one.example.org")
    different.add(group)
    assert groups(*some, different=Different("https://one.example.org").pairs) == []
    # The ids are of one server
    assert groups(*some, different=Different("https://two.example.org").pairs)
    different.remove(group)
    assert not Different("https://one.example.org").pairs


def test_a_file_that_someone_broke(folder):
    Different.path().parent.mkdir(parents=True)
    for text in ("{", "[]"):
        Different.path().write_text(text)
        assert not Different("https://one.example.org").pairs
