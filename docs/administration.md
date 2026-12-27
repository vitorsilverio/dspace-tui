# People, groups and registries

Press `5` for the administration, after a login. The tab is there for administrators of the repository, and shows only the
groups to people who manage the groups of their communities or collections.

![The people of a repository](people.png)

This page is about the first lists. The others are about [what waits for a review](reviews.md#submissions-that-wait), the
[metadata check-up](checkup.md) and the [repeated items](repeated.md), the
[withdrawn or hidden items](content.md#the-item-itself), [the system](system.md) and [other systems](integrations.md).

Choose a list at the left side and press `enter`. Then:

- `f` finds something by a part of its name.
- `enter` opens or changes what is under the cursor.
- `a` creates a new one.
- `del` deletes it. The app says what is lost with it, and asks first.

## People
![A person and their groups](person.png)

A person has a name, an email, and whether they can log in. Under it are their groups. `a` adds the person to another one, and
`del` takes them out of the one under the cursor.

A new person has no password. Press `p` to send them an email with a link to choose one. The same key helps who forgot theirs.
Nobody sees or types the password of someone else here.

## Groups
Most of the permissions in DSpace go to groups. `enter` opens one, with the people and the other groups in it. Everyone in a
group that is inside another one counts for both.

DSpace names the groups of a collection with a long code. The app shows what they are for instead, such as *Reviewers of
Theses*. These groups, `Anonymous` and `Administrator` keep their names.

## Roles in a community or a collection
Press `3`, choose a community or a collection, press `e` and open **Roles**.

![The roles of a collection](roles.png)

| Role | What they do |
| --- | --- |
| Administrators | Change the community or collection, and everything in it |
| Submitters | Submit items to the collection |
| Readers of new items and files | See what comes in from now on. What is already there keeps its permissions |
| Reviewers, editors and final editors | Decide on the submissions. A step without a group is left out of the review |

`enter` on a role that nobody has creates a group for it, and opens it so that you add people. `del` deletes the group, and
everyone in it loses the role.

## Metadata fields and schemas
**Metadata fields** has every field of every schema. To create one, write its whole name, such as `local.subject.area`. Its
schema has to exist, and you create it in **Metadata schemas**. The name of a field can't change later, but the note about what
it is for can.

The server refuses to delete a field that some item still uses.

## File formats
**File formats** has the kinds of file that the repository recognizes by their extensions, and how much it promises to keep
each one usable. When one is deleted, its files stay, with an unknown format.
