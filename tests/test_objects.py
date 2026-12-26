import pytest
from dspace import DSpaceObject
from dspace import FacetValue
from dspace import Metadata

from dspace_tui import objects


@pytest.mark.parametrize(
    "text, expected",
    [("Ação\n\tnova", "Ação\n\tnova"), ("a\x1b[2Jb\x9bc\r", "a[2Jbc"), (None, ""), ("日本語", "日本語")],
)
def test_clean(text, expected):
    assert objects.clean(text) == expected


def test_an_object_with_almost_nothing():
    empty = DSpaceObject(type="item", metadata={"dc.title": [Metadata(value=None)]})
    assert objects.title(empty) == "Untitled"
    assert objects.authors(empty) == []
    assert objects.added(empty) == ""
    assert objects.abstract(empty) == ""
    assert objects.web_address("https://example.org", empty) is None


@pytest.mark.parametrize(
    "fields, name",
    [
        ({"person.familyName": "Doe", "person.givenName": "Jane"}, "Doe, Jane"),
        ({"person.familyName": "Doe"}, "Doe"),
        ({"organization.legalName": "Doe Institute"}, "Doe Institute"),
    ],
)
def test_the_name_of_a_person_or_organization(fields, name):
    metadata = {field: [Metadata(value=value)] for field, value in fields.items()}
    assert objects.title(DSpaceObject(type="item", metadata=metadata)) == name


def test_web_address_is_only_a_web_page():
    item = DSpaceObject(type="item", handle="123/4 5")
    assert objects.web_address("https://example.org/", item) == "https://example.org/handle/123/4%205"
    assert objects.web_address("file:///etc", item) is None


@pytest.mark.parametrize(
    "size, text", [(None, ""), (0, "0 B"), (999, "999 B"), (1500, "1.5 kB"), (250_000_000, "250 MB"), (5e12, "5.0 TB")]
)
def test_file_size(size, text):
    assert objects.file_size(size) == text


def test_facet_names():
    assert objects.facet_name("dateIssued") == "Date issued"
    assert objects.facet_name("fundingAgency_name") == "Funding agency name"
    assert objects.facet_label("dateIssued", "2009 - 2009") == "2009"
    assert objects.facet_label("has_content_in_original_bundle", "true") == "Yes"


def test_a_facet_value_with_an_authority():
    link = {"search": {"href": "http://x/objects?f.author=0b5f-1,authority&query=f.author"}}
    found = objects.facet_filter("author", FacetValue(label="Doe, Jane", count=1, _links=link))
    assert (found.value, found.operator) == ("0b5f-1", "authority")
    found = objects.facet_filter("author", FacetValue(label="Doe, Jane", count=1))
    assert (found.value, found.operator) == ("Doe, Jane", "equals")
