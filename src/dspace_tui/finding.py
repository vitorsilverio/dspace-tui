"""Opening something by what people have in an email or in a citation: its handle, its DOI, its address or its uuid."""

import re

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceObject

from dspace_tui.connection import ServerProblem
from dspace_tui.entities import UUID

# How DSpace knows a DOI
DOI = re.compile(r"(?:doi:\s*|(?:https?://)?(?:dx\.)?doi\.org/)?(10\.\d+(?:\.\d+)*/\S+)", re.IGNORECASE)


def ways_to_say(text: str) -> list[str]:
    """What to ask the server for, from what someone wrote. The handle is first, because it can look like a DOI."""
    text = text.strip()
    # The addresses of the web interface, and hdl.handle.net/123/4
    handle = re.sub(r"^(?:hdl:\s*|(?:https?://)?hdl\.handle\.net/|https?://.*?/handle/)", "", text, flags=re.IGNORECASE)
    handle = re.split(r"[?#]", handle)[0].rstrip("/")
    doi = DOI.fullmatch(text)
    return [f"doi:{doi[1]}"] if doi and doi[1] != text else [handle, f"doi:{doi[1]}"] if doi else [handle]


async def find(client: AsyncDSpaceClient, text: str) -> DSpaceObject:
    """The item, community or collection. For a file, it is the item that has it."""
    found = None
    ids = [match[0] for match in UUID.finditer(text)]
    asks = [lambda: client.find_object(ids[-1])] if ids else []
    asks += [] if ids else [lambda name=name: client.find_by_identifier(name) for name in ways_to_say(text) if name]
    if own := re.search(r"/(?:entities/[^/]+|items)/([^/?#]+)", text) if not ids else None:
        asks = [lambda: client.find_item_by_custom_url(own[1])]
    for ask in asks:
        try:
            found = await ask()
            break
        except DSpaceApiError as error:
            # It says 400 to what it can't read as an identifier
            if error.dspace_error.status not in (400, 404, 422):
                raise
    if found and found.type == "bitstream":
        found = await client.get_bitstream_bundle(found)
    if found and found.type == "bundle":
        found = await client.get_bundle_item(found)
    if found is None or found.type not in ("item", "community", "collection"):
        raise ServerProblem("The repository has nothing with this handle, DOI or uuid that this app can open.")
    return found
