import pytest
from conftest import log_in


async def open_section(here, name: str) -> None:
    await log_in(here)
    await here.press("5")
    if name != "People":
        await here.point("#sections", name)
    await here.press("enter")


async def fill_in(here, **values) -> None:
    for name, new in values.items():
        here.app.screen.query_one(f"#{name}").value = new
    await here.press("ctrl+s")


async def test_only_administrators_have_the_tab(server, terminal, administered):
    server.may = {"canSubmit"}
    async with terminal(server.url) as here:
        await log_in(here)
        assert "5 Admin" not in here.text
        await here.press("5")
        assert here.app.tab == "home"


async def test_someone_who_only_manages_groups(server, terminal, administered):
    server.may = {"canManageGroups"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("5")
        assert "Groups" in here.text
        assert "People" not in here.text


async def test_logging_out_empties_the_tab(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "People")
        assert "rita@example.org" in here.text
        await here.app.log_out(everywhere=False)
        await here.settle()
        assert "rita@example.org" not in here.text
        assert "Press l to log in" in here.text


# People


async def test_finds_and_edits_a_person(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "People")
        assert "Sam Student" in here.text
        await here.press("f")
        await here.type("rita read")
        await here.pilot.pause(0.5)
        await here.settle()
        assert "Sam Student" not in here.text
        await here.press("enter", "enter")
        for text in ("Person: Rita Reader", "rita@example.org", "Librarians", "Reviewers of [red]Physics"):
            assert text in here.text
        await here.press("enter")
        await fill_in(here, last="Writer", login=False)
        person = administered.objects["eperson/epersons/rita-reader"]
        assert (person["name"], person["canLogIn"]) == ("Rita Writer", False)
        # Only what changed
        assert len(administered.changes) == 2
        assert "Person: Rita Writer" in here.text


async def test_creates_a_person_and_sends_the_link_for_a_password(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "People")
        await here.press("a")
        await fill_in(here, first="Ana", last="Lima")
        assert "Email, which is also the login is missing." in here.text
        await fill_in(here, email="rita@example.org")
        assert "rita@example.org already belongs to someone." in here.text
        await fill_in(here, email="ana@example.org")
        assert "Person: Ana Lima" in here.text
        await here.press("p")
        assert "an email to ana@example.org" in here.text
        await here.press("enter")
        assert administered.emails == ["forgot ana@example.org"]
        assert here.notices == ["The email is on its way to ana@example.org"]
        await here.press("escape")
        assert "Ana Lima" in here.text


async def test_puts_a_person_in_a_group_and_takes_them_out(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "People")
        await here.point("#records", "Sam Student")
        await here.press("enter", "a")
        # Everyone is in Anonymous, so it is not a choice
        assert "Librarians" in here.text
        assert "Anonymous" not in here.text
        await here.type("libr")
        await here.pilot.pause(0.5)
        await here.settle()
        await here.press("enter", "enter")
        assert "sam-student" in administered.members["librarians"]
        await here.point("#form", "Librarians")
        await here.press("delete")
        assert "loses what the group Librarians may do" in here.text
        await here.press("up", "enter")
        assert "sam-student" not in administered.members["librarians"]


async def test_deletes_a_person(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "People")
        await here.point("#records", "Sam Student")
        await here.press("delete")
        assert "They lose their login" in here.text
        await here.press("up", "enter")
        assert here.notices == ["Sam Student was deleted"]
        assert "Sam Student" not in here.app.screen.query_one("#records").items


async def test_a_refusal_says_why(server, terminal, administered):
    server.broken.add("/server/api/eperson/epersons/sam-student")
    async with terminal(server.url) as here:
        await open_section(here, "People")
        await here.point("#records", "Sam Student")
        await here.press("delete", "up", "enter")
        assert here.notices == ["The server answered 500: It broke"]
        assert "Sam Student" in here.text


# Groups


async def test_the_groups_have_names_for_people(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "Groups")
        assert "Reviewers of [red]Physics" in here.text
        assert "of the system" in here.text
        await here.point("#records", "Administrator")
        await here.press("delete")
        assert here.notices == ["DSpace needs this group."]


async def test_who_is_in_a_group(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "Groups")
        await here.point("#records", "Librarians")
        await here.press("enter")
        for text in ("Group: Librarians", "They keep the collections", "Students", "People (1)", "rita@example.org"):
            assert text in here.text
        await here.press("a", "enter")
        # Rita is already in it
        assert "Sam Student" in here.text
        await here.press("tab", "enter")
        assert administered.members["librarians"] == ["rita-reader", "students", "sam-student"]
        await here.point("#form", "Students")
        await here.press("delete", "up", "enter")
        assert administered.members["librarians"] == ["rita-reader", "sam-student"]


async def test_creates_and_renames_a_group(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "Groups")
        await here.press("a")
        await fill_in(here, name="Librarians")
        assert "There is a group with this name already." in here.text
        await fill_in(here, name="Curators", description="They look after the data")
        assert "Group: Curators" in here.text
        await here.press("enter")
        await fill_in(here, name="Data curators", description="")
        group = administered.objects["eperson/groups/curators"]
        assert (group["name"], group["metadata"]) == ("Data curators", {})


async def test_the_name_of_a_group_with_a_role_stays(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "Groups")
        await here.point("#records", "Reviewers of [red]Physics")
        await here.press("enter")
        assert "Role" in here.text
        await here.press("enter")
        assert "Edit this group" not in here.text


# Registries


async def test_metadata_fields(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "Metadata fields")
        for text in ("dc.date.issued", "dc.title", "The name", "local.subject"):
            assert text in here.text
        await here.press("a")
        await fill_in(here, name="local")
        assert "Write it as schema.element" in here.text
        await fill_in(here, name="other.subject")
        assert "There is no schema other." in here.text
        await fill_in(here, name="local.subject.area", note="The area")
        assert "local.subject.area" in here.text
        assert administered.changes[-1][2]["element"] == "subject"
        await here.point("#records", "dc.title")
        await here.press("enter")
        await fill_in(here, note="The main name")
        assert administered.objects["core/metadatafields/0"]["scopeNote"] == "The main name"


async def test_metadata_schemas(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "Metadata schemas")
        await here.press("a")
        await fill_in(here, prefix="thesis", namespace="http://example.org/thesis/")
        assert "http://example.org/thesis/" in here.text
        await here.point("#records", "local")
        await here.press("delete")
        assert "All its fields are deleted with it" in here.text
        await here.press("up", "enter")
        assert "core/metadataschemas/1" not in administered.objects


async def test_file_formats(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_section(here, "File formats")
        await here.point("#records", "PNG")
        await here.press("enter")
        await fill_in(here, extensions="png, .apng ,", support="SUPPORTED")
        changed = administered.objects["core/bitstreamformats/1"]
        assert (changed["extensions"], changed["supportLevel"]) == (["png", "apng"], "SUPPORTED")
        await here.press("a")
        await fill_in(here, name="Markdown", mimetype="text/markdown")
        assert "text/markdown" in here.text


# Roles


async def open_roles(here, name: str) -> None:
    await log_in(here)
    await here.press("3", "enter")
    tree = here.app.screen.query_one("#tree")
    if name != "Theses":
        tree.move_cursor(tree.root.children[0].children[0])
    await here.pilot.pause(0.4)
    await here.settle()
    await here.press("e")
    await here.point("OptionList", "Roles")
    await here.press("enter")


async def test_the_roles_of_a_collection(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_roles(here, "[red]Physics")
        for text in ("Administrators", "Everyone", "Final editors", "1 in the group"):
            assert text in here.text
        # Someone for a role that nobody has
        await here.point("#form", "Editors")
        await here.press("enter", "enter")
        assert "Editors of [red]Physics" in here.text
        await here.press("a", "enter", "tab", "enter", "escape")
        assert len(administered.roles) == 3
        assert here.text.count("1 in the group") == 2
        # And take one away
        await here.point("#form", "Reviewers")
        await here.press("delete")
        assert "Everyone in the group loses the role" in here.text
        await here.press("up", "enter")
        assert "core/collections/collection-1/workflowGroups/reviewer" not in administered.roles


async def test_the_administrators_of_a_community(server, terminal, administered):
    async with terminal(server.url) as here:
        await open_roles(here, "Theses")
        assert "Administrators" in here.text
        assert "Submitters" not in here.text
        await here.press("enter", "enter")
        assert "core/communities/community-1/adminGroup" in administered.roles


@pytest.mark.parametrize(
    "feature, label", [("canManageSubmitterGroup", "Submitters"), ("canManagePolicies", "Readers")]
)
async def test_only_the_roles_that_the_person_may_give(server, terminal, administered, managed, feature, label):
    managed.may = {feature}
    async with terminal(server.url) as here:
        await open_roles(here, "[red]Physics")
        assert label in here.text
        assert "Administrators" not in here.text
