"""Checks on a disposable DSpace. The README says how to start it. Run with ``pytest -m server``."""

import os

import pytest
from test_app import shown

pytestmark = pytest.mark.server

SERVER = os.environ.get("DSPACE_SERVER", "http://localhost:8080/server")


async def test_opens_a_real_server():
    text = await shown(SERVER)
    print(text)
    assert "DSpace " in text
