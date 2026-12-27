"""The researcher profile of who is logged in: the item that describes them, and what goes from it to ORCID."""

from typing import Any

from dspace import DSpaceApiError
from dspace import DSpaceItem
from dspace import DSpaceObject
from dspace import ResearcherProfile
from dspace.dspace_objects import OrcidMode
from dspace.dspace_objects import OrcidProfileData
from dspace.dspace_objects import OrcidQueueEntry
from dspace.dspace_objects import SuggestionTarget

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import allowed
from dspace_tui.manage import attempt
from dspace_tui.orcid import ConnectScreen
from dspace_tui.orcid import connect
from dspace_tui.quality import source_name
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.suggestions import SuggestionsScreen

MODES = {
    OrcidMode.MANUAL: "Only when you send it, one by one",
    OrcidMode.BATCH: "By itself, from time to time",
}
OPERATIONS = {"INSERT": "Add", "UPDATE": "Change", "DELETE": "Take out"}
RECORDS = {
    "EXTERNAL_IDS": "Identifier",
    "KEYWORDS": "Keyword",
    "OTHER_NAMES": "Other name",
    "RESEARCHER_URLS": "Address of a site",
}
SENDS = {
    OrcidProfileData.BIOGRAPHICAL: "Names, country and keywords",
    OrcidProfileData.IDENTIFIERS: "Identifiers and addresses of sites",
}


class ProfileScreen(ManageScreen):
    """A profile. Only its owner sees what waits for ORCID, so there is no way to open the one of someone else."""

    def __init__(self, tab: str):
        super().__init__(DSpaceObject(type="profile"), tab)
        self.profile: ResearcherProfile | None = None
        self.item: DSpaceItem | None = None
        self.targets: list[SuggestionTarget] = []
        self.queue: list[OrcidQueueEntry] = []
        self.has_orcid = False
        self.can_disconnect = False

    def show_title(self) -> None:
        self.query_one("#form").border_title = "Your researcher profile"

    @property
    def user(self) -> str:
        return self.app.session.user

    async def find(self) -> bool:
        """Everything about the profile, or nothing when there is none yet."""
        client = self.client
        try:
            profile = await client.get_profile(self.user)
        except DSpaceApiError as error:
            if error.dspace_error.status != 404:
                raise
            self.profile = None
            return True
        self.item = await client.get_profile_item(self.user)
        self.has_orcid = bool(await allowed(client, self.user, self.item, "canSynchronizeWithORCID"))
        self.queue = []
        if self.has_orcid and profile.orcid:
            self.queue = await every(client, client.get_orcid_queue(self.item, size=100))
            who = "".join(await self.setting("orcid.disconnection.allowed-users")).lower()
            self.can_disconnect = "owner" in who
        try:
            self.targets = await every(client, client.find_suggestion_targets(self.item))
        except DSpaceApiError:
            # Before DSpace 8 there are none
            self.targets = []
        self.profile = profile
        return True

    async def setting(self, name: str) -> list[str]:
        try:
            return await self.client.get_configuration(name)
        except DSpaceApiError:
            return []

    async def load(self) -> None:
        if self.app.session is None:
            self.query_one("#form", FormList).say("Press l to log in and see yours.")
        elif await self.fill(self.query_one("#form", FormList), self.find):
            self.show()

    def show(self) -> None:
        profile, item = self.profile, self.item
        if profile is None:
            help = "A profile is an item that describes you, with your publications.\n\nPress enter to create yours."
            self.show_rows([Row("Your profile", "You have none yet", help=help, open=self.create)])
            return
        rows = [
            Row("Profile", is_heading=True),
            Row(
                "Name",
                objects.title(item),
                help=f"{objects.title(item)}\n\nPress enter to open it, and del to delete the profile.",
                open=lambda: self.app.open_item(item),
                delete=self.delete,
            ),
            Row(
                "Who sees it",
                "Everyone" if profile.visible else "Only you and administrators",
                help="Press enter to change it.",
                open=lambda: self.change(self.client.set_profile_visible, self.user, not profile.visible),
            ),
        ]
        if targets := [one for one in self.targets if one.total]:
            rows.append(Row("Publications that may be yours", is_heading=True))
            rows += [
                Row(
                    source_name(one.source),
                    f"{one.total:,}",
                    help="Press enter to see them, and to say which ones are yours.",
                    open=lambda one=one: self.app.push_screen(
                        SuggestionsScreen(item.uuid, one.source, "", self.tab), lambda _: self.action_reload()
                    ),
                )
                for one in targets
            ]
        self.show_rows([*rows, *self.orcid_rows()])

    def orcid_rows(self) -> list[Row]:
        profile = self.profile
        if not self.has_orcid:
            return []
        rows = [Row("ORCID", is_heading=True)]
        if not profile.orcid:
            help = (
                "ORCID only lets people agree on its own site.\n\nPress enter to go there, in a window that opens and "
                "closes by itself."
            )
            return [*rows, Row("Your ORCID iD", "Not connected", help=help, open=self.connect)]
        chosen = profile.orcidSynchronization
        data = [SENDS[one].lower() for one in SENDS if one in (chosen.profilePreferences or [])]
        help = "Press enter to choose what goes to ORCID, and when."
        rows += [
            Row(
                "Your ORCID iD",
                objects.one_line(profile.orcid),
                help="It is connected with this profile."
                + ("\n\nPress del to disconnect it. What was already sent stays there." if self.can_disconnect else ""),
                delete=self.disconnect if self.can_disconnect else None,
            ),
            Row("When it is sent", MODES.get(chosen.mode, ""), help=help, open=self.edit),
            Row("Publications", "Yes" if chosen.publicationsPreference == "ALL" else "No", help=help, open=self.edit),
            Row("Projects", "Yes" if chosen.fundingsPreference == "ALL" else "No", help=help, open=self.edit),
            Row("From the profile", "; ".join(data).capitalize() or "Nothing", help=help, open=self.edit),
            Row(f"Waiting to go to ORCID ({len(self.queue):,})", is_heading=True),
        ]
        rows += [
            Row(
                RECORDS.get(one.recordType or "") or objects.readable(one.recordType or "Change"),
                f"{OPERATIONS.get(one.operation or '', '')} {objects.one_line(one.description)}".strip(),
                help=f"{objects.clean(one.description)}\n\nPress enter to send it now, and del to leave it out.",
                open=lambda one=one: self.run_worker(self.send(one), group="change"),
                delete=lambda one=one: self.change(self.client.delete_orcid_queue_entry, one),
            )
            for one in self.queue
        ]
        return rows if self.queue else [*rows, Row("Nothing")]

    # Changing it

    def create(self) -> None:
        self.run_worker(self.look_for_mine(), group="change")

    async def look_for_mine(self) -> None:
        """The repository can have an item about the person already, which then becomes the profile."""
        client, user, email = self.client, self.user, self.app.session.email

        async def find() -> list[DSpaceObject]:
            found = await client.search(f'person.email:"{email}"', configuration="eperson_claims", size=20)
            people = [hit.object for hit in found.hits]
            return [one for one in people if await allowed(client, user, one, "canClaimItem")]

        try:
            people = await self.app.ask(find) if email and '"' not in email else []
        except ServerProblem:
            # Without the answer there is still a new one
            people = []
        choices = {one.uuid: f"Use the one that describes {objects.title(one)}" for one in people}
        choices |= {"new": "Create a new one"}

        def chosen(which: str | None) -> None:
            if which == "new":
                self.change(client.create_profile)
            elif which:
                self.change(client.claim_profile, which)

        self.app.push_screen(Choice("Your researcher profile", choices), chosen)

    def delete(self) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.change(self.client.delete_profile, self.user)

        text = "It is not yours any more. In some repositories its item is deleted too."
        self.app.push_screen(Question("Delete your profile", text, "Delete it", loses_something=True), answer)

    def connect(self) -> None:
        site = objects.one_line(self.client.api_info.dspaceUI).rstrip("/")
        if not site.startswith(("http://", "https://")):
            self.notify("The server doesn't say where its web interface is.", severity="warning")
            return
        client, user, back = self.client, self.user, f"{site}/entities/person/{self.item.uuid}/orcid"

        def done(connected: bool | None) -> None:
            if connected:
                self.notify("Now choose what goes to ORCID.", title="It is connected", markup=False)
                self.action_reload()

        self.app.push_screen(ConnectScreen(lambda: connect(client, user, back)), done)

    def disconnect(self) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.change(self.client.disconnect_orcid, self.user)

        text = "Nothing more goes to ORCID. What was already sent stays there."
        self.app.push_screen(Question("Disconnect from ORCID", text, "Disconnect", loses_something=True), answer)

    def edit(self) -> None:
        old = self.profile.orcidSynchronization
        data = old.profilePreferences or []
        boxes = {
            "mode": Box("When it is sent", old.mode or OrcidMode.MANUAL, options=dict(MODES)),
            "publications": Box("Your publications", old.publicationsPreference == "ALL"),
            "fundings": Box("Your projects", old.fundingsPreference == "ALL"),
            **{one.lower(): Box(label, one in data) for one, label in SENDS.items()},
        }

        async def send(new: dict[str, Any]) -> ResearcherProfile:
            return await self.client.set_orcid_preferences(
                self.user,
                OrcidMode(new["mode"]),
                new["publications"],
                new["fundings"],
                [one for one in SENDS if new[one.lower()]],
            )

        self.app.push_screen(Form("What goes to ORCID", boxes, send), self.reload_after)

    async def send(self, entry: OrcidQueueEntry) -> None:
        async def work() -> None:
            answer = await self.client.send_to_orcid(entry)
            if not answer.successful:
                why = objects.one_line(answer.responseMessage)[:200] or f"it answered {answer.status}"
                raise ServerProblem(f"ORCID refused it: {why}")

        await attempt(self, work, done="It is in ORCID now")
        self.action_reload()
