import pytest
from depositing import form_field
from dspace import FormField
from dspace import Metadata

from dspace_tui import fields


def a_field(*metadata: str, **properties) -> FormField:
    return FormField(**form_field("Field", *metadata, **properties))


@pytest.mark.parametrize("text", ["2026", "2026-05", "2026-05-31", "2024-02-29"])
def test_dates(text):
    fields.check_date(text)


@pytest.mark.parametrize(
    "text", ["", "26", "2026-13", "2026-02-30", "2026-5", "31/05/2026", "May 2026", "2026-05-31T10"]
)
def test_wrong_dates(text):
    with pytest.raises(ValueError, match="Write the date as"):
        fields.check_date(text)


def test_what_did_not_change_keeps_what_the_server_said():
    field = a_field("dc.subject", repeatable=True)
    old = Metadata(value="Optics", authority="optics-1", confidence=600)
    new = fields.read(field, ["Optics", " Light ", ""], {"Optics": old})
    assert new["dc.subject"][0] is old
    assert new["dc.subject"][1] == Metadata(value="Light")


def test_only_one_value():
    with pytest.raises(ValueError, match="Only one value"):
        fields.read(a_field("dc.title"), ["One", "Two"], {})


def test_the_first_language_of_the_field():
    field = a_field("dc.title", languageCodes=[{"display": "English", "code": "en"}, {"display": "N/A", "code": ""}])
    assert fields.read(field, ["Light"], {})["dc.title"][0].language == "en"


def test_kinds_go_to_their_metadata():
    field = a_field("ISSN=dc.identifier.issn", "ISBN=dc.identifier.isbn", repeatable=True)
    values = fields.read(field, ["ISBN: 978-1", "issn: 1234: 5"], {})
    assert [value.value for value in values["dc.identifier.isbn"]] == ["978-1"]
    assert [value.value for value in values["dc.identifier.issn"]] == ["1234: 5"]
    assert fields.lines_of(field, values) == ["ISSN: 1234: 5", "ISBN: 978-1"]


@pytest.mark.parametrize(
    "scope, visibility, phase, expected",
    [
        (None, None, "submission", ""),
        ("SUBMISSION", {"main": None, "other": "READONLY"}, "submission", ""),
        ("SUBMISSION", {"main": None, "other": "READONLY"}, "workflow", "readonly"),
        ("workflow", {"main": None, "other": "hidden"}, "submission", "hidden"),
        (None, {"main": "read-only"}, "workflow", "readonly"),
    ],
)
def test_who_may_change_a_step(scope, visibility, phase, expected):
    assert fields.access(scope, visibility, phase) == expected


def test_links_to_other_items_need_a_field_for_them():
    field = a_field("dc.contributor.author")
    linked = {"dc.contributor.author": [Metadata(value="Doe, Jane", authority="virtual::12")]}
    assert fields.only_on_the_web(field, linked)
    assert not fields.only_on_the_web(field, {})
    field = a_field("dc.contributor.author", selectableRelationship={"relationshipType": "isAuthorOfPublication"})
    assert not fields.only_on_the_web(field, linked)
    assert fields.only_on_the_web(a_field("dc.title", kind="inline-group"), {})
