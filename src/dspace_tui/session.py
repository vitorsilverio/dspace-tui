"""Who is logged in, and what they may do."""

from dataclasses import dataclass

from dspace import DSpaceClient

from dspace_tui import objects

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


def read_session(client: DSpaceClient) -> Session | None:
    """Ask the server who is logged in. It takes several requests, so call it in the background."""
    user = client.get_current_user()
    if user is None:
        return None
    site = client.get_sites().objects[0]
    return Session(
        user=user.uuid,
        name=objects.one_line(user.name) or objects.one_line(user.email),
        email=objects.one_line(user.email),
        groups=tuple(
            objects.one_line(group.name) for group in client.iterate(client.get_eperson_memberships(user, size=100))
        ),
        may=frozenset(name for name in PERMISSIONS if client.get_authorizations(site, user, name).objects),
    )
