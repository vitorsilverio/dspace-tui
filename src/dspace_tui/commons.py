"""The Creative Commons license of a submission, by the answers to a few questions."""

from collections.abc import Callable
from typing import Any

from dspace.dspace_objects import CreativeCommonsLicense

from dspace_tui import objects
from dspace_tui.connection import every
from dspace_tui.dialogs import Choice
from dspace_tui.manage import attempt
from dspace_tui.widgets import ServerScreen

# Newer servers only answer with the names of the texts, for the web interface to translate
TEXTS = {
    "cc-license.commercial.label": "Allow commercial uses of your work?",
    "cc-license.commercial.option.yes.label": "Yes",
    "cc-license.commercial.option.no.label": "No",
    "cc-license.derivatives.label": "Allow modifications of your work?",
    "cc-license.derivatives.option.yes.label": "Yes",
    "cc-license.derivatives.option.sharealike.label": "Yes, as long as others share alike",
    "cc-license.derivatives.option.no.label": "No",
    "cc-license.jurisdiction.label": "Jurisdiction of your license",
}


def text_of(label: str | None, name: str) -> str:
    label = objects.one_line(label)
    return TEXTS.get(label) or (label if label and not label.startswith("cc-license.") else objects.readable(name))


async def choose_license(screen: ServerScreen, has_one: bool, chosen: Callable[[str | None], Any]) -> None:
    """Ask which license it is. Its address goes to ``chosen``, or None to have no license."""
    client = screen.client
    found: list[CreativeCommonsLicense] = []

    async def find() -> None:
        found.extend(await every(client, client.get_cc_licenses(size=100)))

    if not await attempt(screen, find):
        return
    licenses = {one.id: one for one in found}
    choices = {name: objects.one_line(one.name) for name, one in licenses.items()}
    if has_one:
        choices["none"] = "No Creative Commons license"
    if not choices:
        screen.notify("The server has no Creative Commons licenses to choose from now.", severity="warning")
        return

    def choose(name: str | None) -> None:
        if name == "none":
            chosen(None)
        elif name:
            ask(licenses[name], {})

    def ask(license: CreativeCommonsLicense, answers: dict[str, str]) -> None:
        """The next question, or the license when there are no more."""
        if len(answers) == len(license.fields):
            screen.run_worker(finish(license, answers), group="license", exclusive=True)
            return
        question = license.fields[len(answers)]
        options = {one.id: text_of(one.label, one.id) for one in question.enums}
        if len(options) == 1:
            # Nothing to choose
            ask(license, {**answers, question.id: next(iter(options))})
            return

        def answer(which: str | None) -> None:
            if which is not None:
                ask(license, {**answers, question.id: which})

        screen.app.push_screen(Choice(text_of(question.label, question.id), options), answer)

    async def finish(license: CreativeCommonsLicense, answers: dict[str, str]) -> None:
        address: list[str] = []

        async def find() -> None:
            address.append(await client.find_cc_license_uri(license, answers))

        if await attempt(screen, find):
            chosen(address[0])

    screen.app.push_screen(Choice("Which license", choices), choose)
