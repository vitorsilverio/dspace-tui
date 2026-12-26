"""Who is logged in, and what they may do."""

import asyncio
from dataclasses import dataclass

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError

from dspace_tui import objects
from dspace_tui.connection import every

# What matters to this app of what the server can allow in the whole site. dspace-angular asks for the same features to
# choose the entries of its menu
PERMISSIONS = {
    "administratorOf": "Administer the whole repository",
    "isCommunityAdmin": "Administer communities",
    "isCollectionAdmin": "Administer collections",
    "canManageGroups": "Manage groups",
    "canSubmit": "Submit items",
    "canEditItem": "Edit items",
}


@dataclass(frozen=True)
class Session:
    """A login."""

    user: str
    name: str
    email: str
    groups: tuple[str, ...]
    # The names of the PERMISSIONS
    may: frozenset[str]
    # The names of the scripts of the server that they can run
    scripts: frozenset[str] = frozenset()

    @property
    def is_administrator(self) -> bool:
        """Whether there is something for them in the administration."""
        return bool({"administratorOf", "canManageGroups"} & self.may)


async def find_scripts(client: AsyncDSpaceClient) -> frozenset[str]:
    """The names of what the user can run on the server. Not having them is no reason to refuse a login."""
    try:
        return frozenset(script.name for script in await every(client, client.get_scripts(size=100)))
    except DSpaceApiError:
        return frozenset()


async def read_session(client: AsyncDSpaceClient) -> Session | None:
    """Ask the server who is logged in, and what they may do."""
    user = await client.get_current_user()
    if user is None:
        return None
    site = (await client.get_sites()).objects[0]
    groups, scripts, *rights = await asyncio.gather(
        every(client, client.get_eperson_memberships(user, size=100)),
        find_scripts(client),
        *(client.get_authorizations(site, user, name) for name in PERMISSIONS),
    )
    return Session(
        user=user.uuid,
        name=objects.one_line(user.name) or objects.one_line(user.email),
        email=objects.one_line(user.email),
        groups=tuple(objects.one_line(group.name) for group in groups),
        may=frozenset(name for name, right in zip(PERMISSIONS, rights, strict=True) if right.objects),
        scripts=scripts,
    )
