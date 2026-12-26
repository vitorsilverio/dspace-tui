# Manage the content

Press `e` on an item, or on a community or a collection in the tree. The menu only has what the server lets you do with it, so
an administrator of a collection sees less than an administrator of the whole repository. Without `Manage` in the footer, you
can't change anything there.

![What an administrator can do with an item](manage.png)

## Metadata
**Edit the metadata** has every value of every field, also the ones that the submission form doesn't show.

![The metadata of an item, to edit](metadata.png)

- `enter` edits a value and its language, `a` adds one, and `del` removes one.
- When you add one, type part of the name of the field to choose it from the ones that the repository has.
- Each change is saved at once. If someone else changed the same value while you were writing, nothing is overwritten, and the
  app tells you.
- Values that come from a related item, such as a person, can only be changed there.
- A new text loses the authority of the old one, because it was about the old text. Changing only the language keeps it.

## Files
**Files** has all the files of the item, in the groups that DSpace keeps them in. People see the ones in `ORIGINAL`. The others
have what the repository makes or keeps, such as thumbnails and the license.

- `u` adds a file, and shows how far the upload is.
- `enter` on a file downloads it, changes its name and description, makes it the one that opens first, or shows who can open
  it.
- `K` and `J` move it up and down.
- `del` deletes it.

## Permissions
**Permissions** says who may do what with the item and with each of its files, or with a community or a collection.

![The permissions of an item](permissions.png)

- `a` gives a permission to a group or to one person, for what is under the cursor. The group `Anonymous` is everyone.
- `enter` changes what they may do, and between which days.
- `del` takes it away. Administrators of the repository can always do everything.

For an **embargo** of a file, open the permission `READ` of `Anonymous` for that file and write the day when it ends in *From
this day on*.

In a collection, `DEFAULT_ITEM_READ` and `DEFAULT_BITSTREAM_READ` are for the items and files that are added from now on. The
ones that are already there don't change.

## The item itself
| Choice | What happens |
| --- | --- |
| Hide it from the searches | Only people with its address find it. *Show it in the searches* undoes it |
| What waits for a decision about it | What [other services and people](integrations.md#quality-assurance) say that could be better |
| Move it to another collection | It goes to another collection where you can submit, with its own permissions or with the ones of the collection |
| Give it a DOI | DSpace [registers it](integrations.md#doi) later |
| Withdraw it | It leaves the repository, but nothing is deleted. *Put it back in the repository* undoes it |
| Delete it | The item and its files are gone. Nobody can bring them back |

## Communities and collections
Press `3` for the tree, and `e` on a community or a collection.

![A new collection](new-collection.png)

- **New community** and **New collection** ask for its name, descriptions and copyright. Repositories with different kinds of
  item, such as people and projects, also ask for the kind that a new collection has.
- **Edit it** changes the same fields, and **All its metadata** any other.
- **Delete it** also deletes everything inside, so the app asks you to type `delete`.
- **Copy items from another repository** fills a collection [through OAI-PMH](integrations.md#copy-items-from-another-repository).
- **Roles** says who [administers, submits, reads and reviews](administration.md#roles-in-a-community-or-a-collection).
