"""The home page: what the repository is, what is in it and what came in last."""

from contextlib import suppress
from functools import partial
from typing import Any

from dspace import DSpaceObject
from dspace import DSpaceResponsePage
from dspace import Facet
from dspace import SearchResults
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.reactive import reactive
from textual.widgets import Footer
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import together
from dspace_tui.manage import allowed
from dspace_tui.statistics import FEATURE
from dspace_tui.statistics import StatisticsScreen
from dspace_tui.system import left
from dspace_tui.widgets import Columns
from dspace_tui.widgets import FacetList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar


class Repository(Static):
    """Which server it is, and how much is in it."""

    # How far the numbers are, from the old ones to the new
    counted: reactive[float] = reactive(1.0, init=False)

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(markup=False, **kwargs)
        self.counts: dict[str, int | None] = {}
        self.before: dict[str, int | None] = {}

    def draw(self) -> None:
        info = self.app.client.api_info
        parts = [
            (objects.one_line(info.dspaceName), "bold $text-accent"),
            f"\n{objects.one_line(info.dspaceVersion)}\n",
            (objects.one_line(info.dspaceServer), "$foreground 60%"),
            "\n\n",
        ]
        for name, count in self.counts.items():
            old = self.before.get(name) or 0
            shown = "?" if count is None else f"{round(old + (count - old) * self.counted):,}"
            parts += [(shown, "bold $primary"), f" {name}   "]
        self.update(Content.assemble(*parts))

    def show(self, counts: dict[str, int | None]) -> None:
        """The numbers go from the ones that were there to the new ones."""
        self.before, self.counts = self.counts, counts
        self.set_reactive(Repository.counted, 0.0)
        self.animate("counted", 1.0, duration=0.8, easing="out_cubic")

    def watch_counted(self) -> None:
        self.draw()


class HomeScreen(ServerScreen):
    """The home page."""

    AUTO_FOCUS = "#recent"
    BINDINGS = [Binding("t", "statistics", "Statistics")]
    RECENT = 20

    def __init__(self) -> None:
        super().__init__()
        # The repository itself, when the person may see how much it is visited
        self.site: DSpaceObject | None = None

    def compose(self) -> ComposeResult:
        yield TopBar("home")
        yield Static(id="alert", markup=False)
        with Horizontal(id="overview"):
            yield Repository(id="repository", classes="box")
            yield Columns(id="dates", classes="box")
        with Horizontal():
            yield ResultList(id="recent", classes="box")
            with Vertical(id="most", classes="side"):
                yield FacetList(headings=False, id="authors", classes="box")
                yield FacetList(headings=False, id="subjects", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        for name, title in {
            "repository": "Repository",
            "dates": "Items by date issued",
            "recent": "Recent submissions",
            "authors": "Authors",
            "subjects": "Subjects",
        }.items():
            self.query_one(f"#{name}").border_title = title
        # The name of the repository is there from the start
        self.filled.add(self.query_one("#repository"))
        self.action_reload()

    def action_reload(self) -> None:
        self.query_one("#repository", Repository).draw()
        self.start(self.load_recent(0), "recent")
        self.start(self.load_counts(), "counts")
        self.start(self.load_facets(), "facets")
        self.start(self.load_alert(), "alert")
        self.start(self.load_site(), "site")

    async def load_alert(self) -> None:
        """The warning of the administrators to everyone. Nothing says so when there is none."""
        with suppress(ServerProblem):
            found = await self.app.ask(self.client.get_active_alerts)
            alert = next(iter(found.objects), None)
            widget = self.query_one("#alert", Static)
            widget.display = alert is not None
            if alert:
                remains = left(alert.countdownTo) if alert.countdownTo else ""
                text = objects.one_line(alert.message)
                widget.update(Content.assemble(("⚠ ", "bold"), text, (f"  in {remains}" if remains else "", "bold")))

    async def load_site(self) -> None:
        async def find() -> DSpaceObject | None:
            site = (await self.client.get_sites()).objects[0]
            user = self.app.session.user if self.app.session else None
            return site if await allowed(self.client, user, site, FEATURE) else None

        self.site = None
        with suppress(ServerProblem):
            self.site = await self.app.ask(find)
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return self.site is not None if action == "statistics" else True

    def action_statistics(self) -> None:
        self.app.push_screen(StatisticsScreen(self.site, "home"))

    async def load_counts(self) -> None:
        client = self.client
        ways = {
            "items": partial(client.search, dso_type="item", size=1),
            "collections": partial(client.get_collections, size=1),
            "communities": partial(client.get_communities, size=1),
        }

        async def count() -> list[DSpaceResponsePage | SearchResults | Exception]:
            pages = await together(lambda way: way(), ways.values())
            if all(isinstance(page, Exception) for page in pages):
                raise pages[0]
            return pages

        widget = self.query_one("#repository", Repository)
        if pages := await self.fill(widget, count):
            widget.show(
                {
                    name: None if isinstance(page, Exception) else page.page.totalElements
                    for name, page in zip(ways, pages, strict=True)
                }
            )

    async def load_recent(self, page: int) -> None:
        box = self.query_one("#recent", ResultList)
        found = await self.fill(
            box, self.client.search, dso_type="item", sort="dc.date.accessioned,desc", page=page, size=self.RECENT
        )
        if found:
            items = [hit.object for hit in found.hits]
            box.show(items, page, self.RECENT, found.page.totalElements, "This repository has no items yet.")

    async def load_facets(self) -> None:
        dates = self.query_one("#dates", Columns)
        lists = {name: self.query_one(f"#{name}s", FacetList) for name in ("author", "subject")}
        for widget in lists.values():
            self.begin(widget)
        facets = await self.fill(dates, self.client.search_facets, dso_type="item", size=10) or []
        for widget in lists.values():
            self.end(widget, failed=not facets)
        by_name: dict[str, Facet] = {facet.name: facet for facet in facets}
        for name, widget in lists.items():
            widget.show([by_name[name]] if name in by_name else [])
        if "dateIssued" in by_name:
            values = [(objects.facet_label("dateIssued", v.label), v.count) for v in by_name["dateIssued"].values]
            # Shorter, so that more columns fit
            dates.show(sorted((label.replace(" - ", "-"), count) for label, count in values))
        # Not every repository has these. The recent submissions take their place
        self.query_one("#most").display = any(name in by_name for name in lists)

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.start(self.load_recent(event.page), "recent")

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.open_item(event.item)

    def on_facet_list_chosen(self, event: FacetList.Chosen) -> None:
        self.app.find_with(event.filter, event.label)
