"""Read-only checks against the public DSpace demo site. Run with ``pytest -m demo``."""

import pytest
from test_app import shown

pytestmark = pytest.mark.demo


async def test_opens_the_demo_site():
    text = await shown("demo.dspace.org/server")
    print(text)
    assert "DSpace " in text
