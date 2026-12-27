"""Logging in and out."""

from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterator
from contextlib import suppress
from urllib.parse import urlsplit

from dspace import AsyncDSpaceClient
from dspace import LoginMethod
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Static
from textual.widgets.option_list import Option

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.motion import Status
from dspace_tui.session import PERMISSIONS
from dspace_tui.session import Session
from dspace_tui.session import has_profiles

METHODS = {"shibboleth": "Shibboleth", "oidc": "OpenID Connect", "orcid": "ORCID", "saml": "SAML"}


class LoginScreen(ModalScreen[None]):
    """The ways to log in that the server has."""

    BINDINGS = [Binding("escape", "dismiss", "Back")]

    def __init__(self):
        super().__init__()
        self.in_browser: list[LoginMethod] = []

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = Content(f"Log in to {objects.one_line(self.app.client.api_info.dspaceName)}")
            yield Static(classes="warning")
            yield Input(placeholder="Email or user name", id="user-name", classes="box")
            yield Input(placeholder="Password", id="password", classes="box", password=True)
            yield OptionList(id="methods", classes="box", markup=False)
            yield Status(classes="message")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(".warning").display = not is_safe(self.app.address)
        self.query_one(".warning", Static).update(
            "This address is http and not https, so others on the way can read your password."
        )
        for part in ("#user-name", "#password", "#methods"):
            self.query_one(part).display = False
        self.run_worker(self.load_methods())

    async def load_methods(self) -> None:
        self.query_one(".message", Status).wait("Asking the server how to log in…")
        try:
            methods = await self.app.ask(self.app.client.get_login_methods)
        except ServerProblem as problem:
            self.say(str(problem), "$text-error")
            return
        self.say("")
        self.in_browser = [method for method in methods if method.location]
        # LDAP asks for the same things as a password of DSpace itself
        if with_password := any(method.name in ("password", "ldap") for method in methods):
            self.query_one("#user-name").display = self.query_one("#password").display = True
            self.query_one("#user-name").focus()
        if self.in_browser:
            widget = self.query_one("#methods", OptionList)
            widget.border_title = "In the browser"
            widget.set_options(METHODS.get(method.name, objects.one_line(method.name)) for method in self.in_browser)
            widget.display = True
            if not with_password:
                widget.focus()
        if not with_password and not self.in_browser:
            self.say("This server has no way to log in from here.", "$text-error")

    def say(self, text: str, style: str = "$foreground 60%") -> None:
        self.query_one(".message", Status).say(objects.clean(text), style)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        name, password = self.query_one("#user-name", Input), self.query_one("#password", Input)
        if not name.value.strip():
            name.focus()
        elif not password.value:
            password.focus()
        else:
            user, secret = name.value.strip(), password.value
            password.value = ""
            self.start("Logging in…", lambda client: client.login(user, secret))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        method = self.in_browser[event.option_index].name
        self.start(
            "Finish the login in the window that opens. Your password goes only to that site.",
            lambda client: client.login_with_browser(method),
        )

    def start(self, text: str, how: Callable[[AsyncDSpaceClient], Awaitable[None]]) -> None:
        self.query_one(".message", Status).wait(text)
        self.run_worker(self.log_in(how), group="login", exclusive=True)

    async def log_in(self, how: Callable[[AsyncDSpaceClient], Awaitable[None]]) -> None:
        try:
            await self.app.log_in(how)
        except ServerProblem as problem:
            self.say(str(problem), "$text-error")
        else:
            self.dismiss()
            self.app.run_worker(self.app.settle())


class AccountScreen(ModalScreen[None]):
    """Who is logged in, and the ways to log out."""

    BINDINGS = [Binding("escape", "dismiss", "Back")]

    def compose(self) -> ComposeResult:
        session = self.app.session
        they = "they" if self.app.myself else "you"
        with VerticalScroll(classes="box dialog", can_focus=False) as dialog:
            dialog.border_title = "Account"
            can = [text for name, text in PERMISSIONS.items() if name in session.may]
            yield Static(
                Content.assemble(
                    ("You are acting as\n" if self.app.myself else "", "$foreground 60%"),
                    (session.name, "bold $text-accent"),
                    (f"\n{session.email}", "$foreground 60%"),
                    ("\n\nGroups\n", "$foreground 60%"),
                    ", ".join(session.groups) or "None",
                    (f"\n\nIn the whole site, {they} can\n", "$foreground 60%"),
                    "\n".join(f"✓ {text}" for text in can) or "Only see what is there for everyone",
                )
            )
            yield OptionList(*self.options(session), classes="box")
            yield Status(classes="message")
        yield Footer()

    def options(self, session: Session) -> Iterator[Option]:
        if self.app.myself:
            # To log out would end the sessions of that person
            yield self.option("back", "Back to you", f"Go on as {self.app.myself.name}")
            yield from self.about_them("Their")
            return
        yield self.option("here", "Log out here", "The web interface stays logged in")
        yield self.option("everywhere", "Log out everywhere", "Every session of this account, also on the web")
        yield from self.about_them("Your")
        if "loginOnBehalfOf" in session.may:
            yield self.option("act", "Act as someone else", "See and do what another person can")

    def about_them(self, whose: str) -> Iterator[Option]:
        yield self.option("account", f"{whose} account", "Name, password, and the emails about what is new")

    @staticmethod
    def option(name: str, label: str, about: str) -> Option:
        return Option(Content.assemble(label, (f"\n{about}", "$foreground 60%")), id=name)

    def on_mount(self) -> None:
        self.run_worker(self.look_for_profiles())

    async def look_for_profiles(self) -> None:
        # Without the answer, the window still has what it is for
        with suppress(ServerProblem):
            if await self.app.ask(has_profiles, self.app.client):
                whose = "Their" if self.app.myself else "Your"
                # At the end, so that the cursor stays where it is
                self.query_one(OptionList).add_option(
                    self.option(
                        "profile", f"{whose} researcher profile", f"{whose} publications, and what goes to ORCID"
                    )
                )

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id == "account":
            self.dismiss()
            self.app.open_account()
        elif event.option_id == "profile":
            self.dismiss()
            self.app.open_profile()
        elif event.option_id == "back":
            self.dismiss()
            self.app.action_stop_acting()
        elif event.option_id == "act":
            self.dismiss()
            # The answer comes to whoever opens it, and this window is gone by then
            self.app.call_next(self.app.choose_person)
        else:
            self.run_worker(self.log_out(everywhere=event.option_id == "everywhere"), exclusive=True)

    async def log_out(self, everywhere: bool) -> None:
        try:
            await self.app.log_out(everywhere)
        except ServerProblem as problem:
            self.query_one(".message", Status).say(str(problem), "$text-error")
        else:
            self.dismiss()
            self.app.run_worker(self.app.settle())


def is_safe(address: str) -> bool:
    """Whether a password can go to an address without others reading it."""
    parts = urlsplit(address)
    return parts.scheme == "https" or parts.hostname in ("localhost", "127.0.0.1", "::1")
