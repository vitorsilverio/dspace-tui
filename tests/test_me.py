import hashlib

from conftest import log_in
from depositing import value

from dspace_tui import texts


def names(person: dict) -> dict[str, str]:
    return {field.partition(".")[2]: found[0]["value"] for field, found in person["metadata"].items()}


async def open_account(here) -> None:
    await log_in(here)
    await here.press("l")
    await here.point("OptionList", "Your account")
    await here.press("enter")


async def test_changes_the_name_and_the_language(server, terminal, reader):
    async with terminal(server.url) as here:
        await open_account(here)
        assert "jane@example.org" in here.text and "The one of the repository" in here.text
        await here.point("#form", "First name")
        await here.press("enter")
        here.app.screen.query_one("#first").value = " Joan [b] "
        here.app.screen.query_one("#language").value = "pt-BR"
        await here.press("ctrl+s")
        assert names(reader.person) == {"firstname": "Joan [b]", "lastname": "Doe", "language": "pt-BR"}
        assert "Português do Brasil" in here.text
        # Also in the screens that were open before
        assert "● Joan [b] Doe" in here.text
        await here.press("escape")
        assert "● Joan [b] Doe" in here.text


async def test_keeps_a_language_that_it_does_not_know(server, terminal, reader):
    reader.person["metadata"]["eperson.language"] = [value("pt_BR")]
    async with terminal(server.url) as here:
        await open_account(here)
        assert "pt_BR" in here.text
        await here.point("#form", "Phone")
        await here.press("enter")
        here.app.screen.query_one("#phone").value = "555"
        await here.press("ctrl+s")
        assert names(reader.person) == {"firstname": "Jane", "lastname": "Doe", "language": "pt_BR", "phone": "555"}


async def test_changes_the_password(server, terminal, reader):
    async def write(current: str, new: str, again: str) -> None:
        for name, text in (("current", current), ("new", new), ("again", again)):
            here.app.screen.query_one(f"#{name}").value = text
        await here.press("ctrl+s")

    async with terminal(server.url) as here:
        await open_account(here)
        await here.press("p")
        await write("secret", "long enough", "long enough ")
        assert "not the same in both places" in here.text
        assert "long enough" not in here.text
        await write("other", "long enough", "long enough")
        assert "The current password is another one" in here.text
        await write("secret", "short", "short")
        assert "doesn't accept this password" in here.text
        await write("secret", " long enough", " long enough")
        assert here.notices == ["You have a new password."]
        assert reader.password == " long enough"


async def test_no_password_to_change(server, terminal, reader):
    reader.may -= {"canChangePassword"}
    async with terminal(server.url) as here:
        await open_account(here)
        assert "Password" not in here.text
        await here.press("p")
        assert "Your account" in here.text


async def test_watches_a_collection(server, terminal, reader, managed):
    managed.may = {"canSubscribeDso"}
    server.may = {"canSubmit"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("3")
        await here.pilot.pause(0.3)
        await here.settle()
        # There is nothing else to do with it
        assert "Watch" in here.text and "Manage" not in here.text
        await here.press("w")
        assert "Emails about what is new" in here.text
        here.app.screen.query_one("#WEEKLY").value = True
        await here.press("ctrl+s")
        [one] = reader.subscriptions.values()
        assert (one["_resource"], one["subscriptionParameterList"][0]["value"]) == ("community-1", "W")
        await here.press("w")
        assert here.app.screen.query_one("#WEEKLY").value is True
        here.app.screen.query_one("#WEEKLY").value = False
        await here.press("ctrl+s")
        assert not reader.subscriptions


async def test_the_list_of_what_is_watched(server, terminal, reader):
    reader.subscribe("community-1", "D", "M")
    reader.subscribe("collection-1", "W")
    # Someone deleted it, or closed it
    reader.subscribe("gone", "W")
    async with terminal(server.url) as here:
        await open_account(here)
        assert "Every day, every month" in here.text and "[red]Physics" in here.text
        await here.point("#form", "Theses")
        await here.press("enter")
        here.app.screen.query_one("#DAILY").value = False
        await here.press("ctrl+s")
        assert "Every day" not in here.text and "Every month" in here.text
        await here.point("#form", "[red]Physics")
        await here.press("delete", "enter")
        assert [one["_resource"] for one in reader.subscriptions.values()] == ["community-1", "gone"]


async def test_nothing_is_watched(server, terminal, reader):
    async with terminal(server.url) as here:
        await open_account(here)
        assert "None" in here.text


async def test_reads_and_accepts_the_agreement(server, terminal, reader):
    [site] = server.replies["/server/api/core/sites"][1]["_embedded"]["sites"]
    site["metadata"][texts.AGREEMENT] = [value("Seja bom") | {"language": "pt_BR"}, value("Be [b]good")]
    async with terminal(server.url) as here:
        await open_account(here)
        assert "Not accepted yet" in here.text
        await here.point("#form", "User agreement")
        await here.press("enter")
        assert "Be [b]good" in here.text
        await here.press("up", "enter")
        assert reader.person["metadata"][texts.ACCEPTED][0]["value"] == "true"
        assert here.notices == ["You accepted the agreement."]
        assert "Accepted" in here.text and "Not accepted" not in here.text
        await here.press("enter")
        assert "I accept it" not in here.text and "Close" in here.text
        await here.press("enter")
        assert "Your account" in here.text


async def test_about_the_repository(server, terminal, reader):
    async with terminal(server.url) as here:
        await here.press("i")
        assert "https://repository.example.org" in here.text and "DSpace 10.2" in here.text
        await here.press("enter")
        # Without a login there is nobody to accept it
        assert "I accept it" not in here.text and "/info/end-user-agreement" in here.text
        await here.press("enter")
        await here.point("OptionList", "Privacy statement")
        await here.press("enter")
        assert "/info/privacy" in here.text
        await here.press("enter")


async def test_writes_to_the_repository(server, terminal, reader):
    async with terminal(server.url) as here:
        await here.press("i")
        await here.point("OptionList", "Write to the repository")
        await here.press("enter")
        await here.type("ann")
        await here.press("ctrl+s")
        assert "Write your email" in here.text
        here.app.screen.query_one("#email").value = "ann@example.org"
        await here.press("ctrl+s")
        assert "Write something first" in here.text
        here.app.screen.query_one("TextArea").text = "The map is upside down"
        await here.press("ctrl+s")
        page = "https://repository.example.org/home"
        sent = {"email": "ann@example.org", "message": "The map is upside down", "page": page}
        assert reader.changes == [("POST", "tools/feedbacks", sent)]
        assert here.notices == ["Your message is on its way."]


async def test_no_messages_when_the_server_takes_none(server, terminal, reader):
    reader.may -= {"canSendFeedback"}
    async with terminal(server.url) as here:
        await here.press("i")
        assert "User agreement" in here.text and "Write to the repository" not in here.text


async def test_asks_for_a_copy(server, terminal, reader):
    reader.closed = {"file-1"}
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "Enter asks for a copy" in here.text
        await here.press("enter")
        assert "This file is not open to you" in here.text
        await here.press("ctrl+s")
        assert "Write your name" in here.text
        here.app.screen.query_one("#name").value = "Ann"
        await here.press("ctrl+s")
        assert "Write your email" in here.text
        here.app.screen.query_one("#email").value = "ann@example.org"
        await here.press("ctrl+s")
        [(_, path, sent)] = reader.changes
        assert path == "tools/itemrequests"
        assert sent | {"requestMessage": ""} == {
            "itemId": "item-25",
            "bitstreamId": "file-1",
            "allfiles": False,
            "requestEmail": "ann@example.org",
            "requestName": "Ann",
            "requestMessage": "",
        }
        assert here.notices == ["The request is on its way. The answer comes by email."]


async def test_asks_for_every_file_with_a_login_and_a_captcha(server, terminal, reader):
    reader.closed = {"file-1"}
    reader.settings["request.item.create.captcha"] = ["true"]
    challenge = hashlib.sha256(b"salt7").hexdigest()
    reader.challenge = {"algorithm": "SHA-256", "challenge": challenge, "salt": "salt", "signature": "signed"}
    async with terminal(server.url) as here:
        await log_in(here)
        await here.press("enter", "enter")
        assert "Your email" not in here.text
        here.app.screen.query_one("#what").value = "all"
        here.app.screen.query_one("TextArea").text = "For my class"
        await here.press("ctrl+s")
        [(_, _, sent)] = reader.changes
        assert sent["allfiles"] is True and "bitstreamId" not in sent and sent["requestMessage"] == "For my class"
        assert "/server/api/captcha/challenge" in server.requests


async def test_open_files_only_have_the_download(server, terminal, reader, folder):
    async with terminal(server.url) as here:
        await here.press("enter")
        assert "asks for a copy" not in here.text
        await here.press("enter")
        assert (folder / "thesis.pdf").exists()
