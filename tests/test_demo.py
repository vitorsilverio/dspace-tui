"""Read-only checks against the public DSpace demo site. Run with ``pytest -m demo``."""

import pytest

from dspace_tui.widgets import ResultList

pytestmark = pytest.mark.demo


async def test_goes_through_the_demo_site(terminal):
    async with terminal("demo.dspace.org") as here:
        print(here.text)
        assert here.app.client.api_info.dspaceVersion.startswith("DSpace ")
        assert here.app.screen.query_one("#recent", ResultList).items
        await here.press("enter")
        print(here.text)
        assert "Handle" in here.text
        await here.press("3")
        print(here.text)
        assert here.app.screen.query_one("#tree").root.children
        await here.press("2")
        await here.type("water")
        await here.press("enter")
        print(here.text)
        assert "Authors" in here.text
        assert here.notices == []
