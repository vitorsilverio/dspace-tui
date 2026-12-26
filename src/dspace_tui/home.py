"""The home page: what the repository is, what is in it and what came in last."""

import asyncio

from dspace import Facet
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.widgets import Columns
from dspace_tui.widgets import FacetList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar


class HomeScreen(ServerScreen):
    """The home page."""

    AUTO_FOCUS = "#recent"
    RECENT = 20

    def compose(self) -> ComposeResult:
        yield TopBar("home")
        with Horizontal(id="overview"):
            yield Static(id="repository", classes="box", markup=False)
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
        self.action_reload()

    def action_reload(self) -> None:
        self.show_repository()
        self.start(self.load_recent(0), "recent")
        self.start(self.load_counts(), "counts")
        self.start(self.load_facets(), "facets")

    def show_repository(self, **counts: int | None) -> None:
        info = self.client.api_info
        parts = [
            (objects.one_line(info.dspaceName), "bold $text-accent"),
            f"\n{objects.one_line(info.dspaceVersion)}\n",
            (objects.one_line(info.dspaceServer), "$foreground 60%"),
            "\n\n",
        ]
        for name, count in counts.items():
            parts += [(f"{'?' if count is None else f'{count:,}'}", "bold $primary"), f" {name}   "]
        self.query_one("#repository", Static).update(Content.assemble(*parts))

    async def load_counts(self) -> None:
        box = self.query_one("#repository")
        pages = await asyncio.gather(
            self.fill(box, self.client.search, dso_type="item", size=1),
            self.fill(box, self.client.get_collections, size=1),
            self.fill(box, self.client.get_communities, size=1),
        )
        items, collections, communities = (page.page.totalElements if page else None for page in pages)
        self.show_repository(items=items, collections=collections, communities=communities)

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
        facets = await self.fill(dates, self.client.search_facets, dso_type="item", size=10) or []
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
