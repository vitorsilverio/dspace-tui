"""What people change about themselves: their name, their password, and the emails that they get."""

import asyncio
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceEPerson
from dspace import DSpaceObject
from dspace import Subscription
from dspace.dspace_objects import Frequency
from textual.binding import Binding

from dspace_tui import objects
from dspace_tui import texts
from dspace_tui.about import has_accepted
from dspace_tui.about import show_agreement
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import allowed
from dspace_tui.people import set_text
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

FIELDS = {
    "first": "eperson.firstname",
    "last": "eperson.lastname",
    "phone": "eperson.phone",
    "language": "eperson.language",
}
# The ones that the web interface offers
LANGUAGES = {
    "en": "English",
    "ar": "العربية",
    "bn": "বাংলা",
    "ca": "Català",
    "cs": "Čeština",
    "de": "Deutsch",
    "el": "Ελληνικά",
    "es": "Español",
    "fa": "فارسی",
    "fi": "Suomi",
    "fr": "Français",
    "gd": "Gàidhlig",
    "gu": "ગુજરાતી",
    "hi": "हिंदी",
    "hu": "Magyar",
    "it": "Italiano",
    "kk": "Қазақ",
    "lv": "Latviešu",
    "ml": "മലയാളം",
    "mr": "मराठी",
    "nl": "Nederlands",
    "od": "ଓଡିଆ",
    "pl": "Polski",
    "pt-PT": "Português",
    "pt-BR": "Português do Brasil",
    "ru": "Русский",
    "sr-lat": "Srpski (lat)",
    "sr-cyr": "Српски",
    "sv": "Svenska",
    "te": "తెలుగు",
    "ta": "தமிழ்",
    "tr": "Türkçe",
    "uk": "Українська",
    "vi": "Tiếng Việt",
    "zh-TW": "繁體中文",
}
TIMES = {Frequency.DAILY: "Every day", Frequency.WEEKLY: "Every week", Frequency.MONTHLY: "Every month"}


def boxes_of(person: DSpaceEPerson) -> dict[str, Box]:
    old = {name: objects.first(person, field) for name, field in FIELDS.items()}
    # What another program wrote there stays, unless the person chooses something else
    languages = {"": "The one of the repository", **LANGUAGES}
    if old["language"] not in languages:
        languages[old["language"]] = old["language"]
    return {
        "first": Box("First name", old["first"], required=True),
        "last": Box("Last name", old["last"], required=True),
        "phone": Box("Phone", old["phone"]),
        "language": Box("Language of the emails", old["language"], languages),
    }


async def save(client: AsyncDSpaceClient, person: DSpaceEPerson, new: dict[str, str]) -> None:
    """Send only what changed."""
    old = boxes_of(person)
    patches = []
    for name, field in FIELDS.items():
        if new[name] != old[name].value:
            patches += set_text(person, field, new[name])
    if patches:
        await client.update_eperson_metadata(person, patches)


async def change_password(client: AsyncDSpaceClient, person: DSpaceEPerson, new: dict[str, str]) -> None:
    if new["new"] != new["again"]:
        raise ServerProblem("The new password is not the same in both places.")
    try:
        await client.change_password(person, new["new"], current_password=new["current"])
    except DSpaceApiError as error:
        if error.dspace_error.status == 403:
            raise ServerProblem("The current password is another one.") from error
        if error.dspace_error.status == 422:
            raise ServerProblem("The server doesn't accept this password. It may want a longer one.") from error
        raise


def times_of(subscription: Subscription) -> str:
    return ", ".join(text for one, text in TIMES.items() if one in subscription.frequencies).capitalize()


async def subscription_to(client: AsyncDSpaceClient, user: str, target: DSpaceObject) -> Subscription | None:
    """The emails that someone gets about a community or a collection."""
    return next(iter((await client.find_subscriptions(user, target)).objects), None)


def subscription_form(client: AsyncDSpaceClient, user: str, target: DSpaceObject, old: Subscription | None) -> Form:
    """The window to choose how often the emails come."""

    async def send(new: dict[str, bool]) -> None:
        times = [one for one in TIMES if new[one.name]]
        if old and times:
            await client.update_subscription(old, times)
        elif old:
            await client.delete_subscription(old)
        elif times:
            await client.create_subscription(user, target, times)

    boxes = {one.name: Box(text, old is not None and one in old.frequencies) for one, text in TIMES.items()}
    hint = f"The repository sends you an email with what is new in {objects.title(target)}."
    return Form("Emails about what is new", boxes, send, hint)


class MeScreen(ManageScreen):
    """The account of who is logged in."""

    BINDINGS = [Binding("p", "password", "Password")]

    def __init__(self, tab: str):
        super().__init__(DSpaceObject(type="eperson"), tab)
        self.site: DSpaceObject | None = None
        self.subscriptions: list[tuple[Subscription, DSpaceObject]] = []
        self.has_password = False

    def show_title(self) -> None:
        whose = f"Account of {self.app.session.name}" if self.app.myself else "Your account"
        self.query_one("#form").border_title = whose

    async def load(self) -> None:
        client, user = self.client, self.app.session.user

        async def find() -> tuple[Any, ...]:
            person, site, subscriptions, may = await asyncio.gather(
                client.get_eperson(user),
                texts.read_site(client),
                every(client, client.find_subscriptions(user, size=100)),
                allowed(client, user, DSpaceObject(type="eperson", uuid=user), "canChangePassword"),
            )
            targets = await together(client.get_subscription_target, subscriptions)
            pairs = zip(subscriptions, targets, strict=True)
            # Without the target there is nothing to call it by
            return person, site, [pair for pair in pairs if not isinstance(pair[1], Exception)], bool(may)

        if found := await self.fill(self.query_one("#form", FormList), find):
            self.obj, self.site, self.subscriptions, self.has_password = found
            self.show()

    def show(self) -> None:
        boxes = boxes_of(self.obj)
        change = "Press enter to change it."
        language = boxes["language"]
        rows = [
            Row("About you", is_heading=True),
            Row("Email", objects.one_line(self.obj.email), help="Only an administrator can change it."),
            Row("First name", boxes["first"].value, help=change, open=self.edit),
            Row("Last name", boxes["last"].value, help=change, open=self.edit),
            Row("Phone", boxes["phone"].value, help=change, open=self.edit),
            Row("Language of the emails", language.options[language.value], help=change, open=self.edit),
        ]
        if self.has_password:
            rows.append(Row("Password", "••••••••", help=change, open=self.action_password))
        rows += [
            Row("The rules of the site", is_heading=True),
            Row(
                "User agreement",
                "Accepted" if has_accepted(self.obj) else "Not accepted yet",
                help="Press enter to read it.",
                open=self.read_agreement,
            ),
            Row("Emails about what is new", is_heading=True),
        ]
        rows += [
            Row(
                objects.title(target),
                times_of(subscription) or "Never",
                help=f"{objects.title(target)}\n\nPress enter to change how often, and del to stop them.",
                open=lambda pair=(subscription, target): self.choose_times(*pair),
                delete=lambda pair=(subscription, target): self.stop(*pair),
            )
            for subscription, target in self.subscriptions
        ]
        if not self.subscriptions:
            rows.append(Row("None", " ", help="Press w in a community or a collection to get them."))
        self.show_rows(rows)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return self.has_password if action == "password" else super().check_action(action, parameters)

    def edit(self) -> None:
        form = Form("Your account", boxes_of(self.obj), lambda new: save(self.client, self.obj, new))
        self.app.push_screen(form, self.saved)

    def saved(self, done: bool | None) -> None:
        if done:
            self.action_reload()
            self.app.run_worker(self.app.read_name(), group="name", exclusive=True)

    def action_password(self) -> None:
        boxes = {
            "current": Box("The current one", required=True, is_secret=True),
            "new": Box("The new one", required=True, is_secret=True),
            "again": Box("The new one again", required=True, is_secret=True),
        }

        def saved(done: bool | None) -> None:
            if done:
                self.notify("You have a new password.")

        form = Form("Password", boxes, lambda new: change_password(self.client, self.obj, new))
        self.app.push_screen(form, saved)

    def read_agreement(self) -> None:
        show_agreement(self, self.site, self.obj)

    def choose_times(self, subscription: Subscription, target: DSpaceObject) -> None:
        form = subscription_form(self.client, self.obj.uuid, target, subscription)
        self.app.push_screen(form, self.reload_after)

    def stop(self, subscription: Subscription, target: DSpaceObject) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.change(self.client.delete_subscription, subscription)

        text = f"No more emails about what is new in {objects.title(target)}."
        self.app.push_screen(Question("Stop the emails", text, "Stop them"), answer)
