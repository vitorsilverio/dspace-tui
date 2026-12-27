"""What a script of the server does with an item, a collection or a community, with all that is in it."""

from collections.abc import Callable
from datetime import date
from typing import Any

from dspace import DSpaceObject
from dspace.dspace_objects import AccessCondition
from dspace.dspace_objects import AccessConditionOption
from dspace.dspace_objects import Process

from dspace_tui import objects
from dspace_tui import processes
from dspace_tui.connection import ServerProblem
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Choice
from dspace_tui.session import Session
from dspace_tui.widgets import ServerScreen

# What is in the menu, with the script that does it and what it is for
ACTIONS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "spreadsheet": ("metadata-export", "Export the metadata to a spreadsheet…", ("item", "collection", "community")),
    "archive": ("export", "Export it with its files…", ("item", "collection")),
    "import": ("import", "Import items from a ZIP file…", ("collection",)),
    "curate": ("curate", "Run a curation task…", ("item", "collection", "community")),
    "access": ("bulk-access-control", "Change who can open its files…", ("item", "collection", "community")),
}
# The tasks that come with DSpace. The names of the others only get readable
TASKS = {
    "noop": "Do nothing, only to test",
    "noopdis": "Do nothing with each thing in it, only to test",
    "profileformats": "Count the files of each format",
    "requiredmetadata": "Check that no mandatory metadata is missing",
    "checklinks": "Check that the links in the metadata work",
    "registerdoi": "Register the DOIs",
}
CONDITIONS = {
    "openaccess": "Everyone",
    "administrator": "Only administrators",
    "embargo": "Everyone, after a date",
    "lease": "Everyone, until a date",
}


def actions_for(obj: DSpaceObject, session: Session | None) -> dict[str, str]:
    """The entries of the menu. The person has to administer the object, which its screen already asked for."""
    scripts = session.scripts if session else ()
    return {name: label for name, (script, label, types) in ACTIONS.items() if script in scripts and obj.type in types}


def start(screen: ServerScreen, action: str, obj: DSpaceObject) -> None:
    """Ask for what an action needs, and then go to its process."""
    match action:
        case "spreadsheet":
            export_metadata(screen, obj)
        case "archive":
            export_items(screen, obj)
        case "import":
            import_items(screen, obj)
        case "curate":
            screen.run_worker(curate(screen, obj), group="change")
        case "access":
            screen.run_worker(change_access(screen, obj), group="change")


def export_metadata(screen: ServerScreen, obj: DSpaceObject) -> None:
    def chosen(which: str | None) -> None:
        if which:
            processes.begin(screen, "metadata-export", {"-i": obj.uuid, "-a": which == "all"})

    choices = {"usual": "The metadata that people change", "all": "All of it, with what DSpace keeps for itself"}
    screen.app.push_screen(Choice("Export the metadata", choices), chosen)


def show_form(screen: ServerScreen, form: processes.ScriptForm) -> None:
    screen.app.push_screen(form, lambda done: processes.follow(screen, form.saved) if done else None)


def export_items(screen: ServerScreen, obj: DSpaceObject) -> None:
    client = screen.client
    boxes = {
        "files": Box("With the files", True),
        "migrate": Box("Without its handle and dates, to import it as something new", False),
    }

    async def send(new: dict[str, Any]) -> Process:
        options = {"-t": obj.type.upper(), "-i": obj.uuid, "-n": 1, "-m": new["migrate"], "-x": not new["files"]}
        return await processes.run(client, "export", options)

    hint = "The server makes a ZIP file in the Simple Archive Format, which DSpace can import."
    show_form(screen, processes.ScriptForm(f"Export {objects.title(obj)}", boxes, send, hint))


def import_items(screen: ServerScreen, obj: DSpaceObject) -> None:
    client = screen.client
    boxes = {
        "file": Box("ZIP file, in the Simple Archive Format", is_file=True, required=True),
        "check": Box("Only check it, without adding anything", True),
        "review": Box("Through the review of the collection", False),
        "notify": Box("Send the emails of the review", False),
        "template": Box("Start from the template of the collection", False),
    }

    async def send(new: dict[str, Any]) -> Process:
        options = {
            "-a": True,
            "-c": obj.uuid,
            "-v": new["check"],
            "-w": new["review"],
            "-n": new["notify"],
            "-p": new["template"],
        }
        return await processes.run(client, "import", options, {"-z": new["file"]})

    show_form(screen, processes.ScriptForm(f"Import items to {objects.title(obj)}", boxes, send))


async def ask(screen: ServerScreen, function: Callable[..., Any], *args: Any) -> Any:
    """What a window needs to know before it opens. Without an answer it doesn't open."""
    try:
        return await screen.app.ask(function, *args)
    except ServerProblem as problem:
        screen.notify(str(problem), severity="error", markup=False)
        return None


async def curate(screen: ServerScreen, obj: DSpaceObject) -> None:
    found = await ask(screen, screen.client.get_configuration, "plugin.named.org.dspace.curate.CurationTask")
    if found is None:
        return
    # Each one is written as "org.example.Task = name"
    names = [objects.one_line(line).rpartition("=")[2].strip() for line in found]
    choices = {name: TASKS.get(name) or objects.readable(name) for name in names if name}

    def chosen(task: str | None) -> None:
        if task:
            processes.begin(screen, "curate", {"-t": task, "-i": obj.handle})

    screen.app.push_screen(Choice(f"Curate {objects.title(obj)}", choices), chosen)


async def change_access(screen: ServerScreen, *targets: DSpaceObject) -> None:
    client = screen.client
    options = await ask(screen, client.get_bulk_access_options)
    if options is None:
        return
    known = {one.name: one for one in options.bitstreamAccessConditionOptions}
    boxes = {
        "who": Box("Who can open them", next(iter(known)), options={name: label_of(name) for name in known}),
        "date": Box("The date, when there is one", hint="Such as 2027-01-31"),
        "add": Box("Keep the conditions that they have, and add this one", False),
    }

    async def send(new: dict[str, Any]) -> Process:
        condition = condition_of(known[new["who"]], new["date"])
        return await client.change_access(list(targets), files=[condition], replace=not new["add"])

    [obj, *others] = targets
    inside = "its files" if obj.type == "item" else f"the files of all the items in this {obj.type}"
    name = objects.title(obj)
    if others:
        inside, name = "the files of all of them", f"{len(targets):,} items"
    show_form(screen, processes.ScriptForm(f"Access to {name}", boxes, send, f"It changes {inside}."))


def label_of(condition: str) -> str:
    return CONDITIONS.get(condition) or objects.readable(condition)


def condition_of(option: AccessConditionOption, text: str) -> AccessCondition:
    """The condition as the server wants it. A date only goes with the ones that have it."""
    needs = option.hasStartDate or option.hasEndDate
    if not needs:
        return AccessCondition(name=option.name)
    try:
        day = date.fromisoformat(text)
    except ValueError as error:
        raise ServerProblem("Write the date as 2027-01-31.") from error
    return AccessCondition(
        name=option.name, startDate=day if option.hasStartDate else None, endDate=day if option.hasEndDate else None
    )
