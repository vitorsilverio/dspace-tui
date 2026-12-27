# Manage the content

Press `e` on an item, or on a community or a collection in the tree. The menu only has what the server lets you do with it, so
an administrator of a collection sees less than an administrator of the whole repository. Without `Manage` in the footer, you
can't change anything there.

![What an administrator can do with an item](manage.png)

## Metadata
**Edit the metadata** has every value of every field, also the ones that the submission form doesn't show.

![The metadata of an item, to edit](metadata.png)

- `enter` edits a value and its language, `a` adds one, and `del` removes one.
- The values of every language are there, whatever the language of the server is. When the server hides some from you, such as
  the ones that only administrators see, the app says so and doesn't change that field, because it could change the wrong one.
- A value that only some people see, such as the email of a person in DSpace 10, stays that way when you change it.
- Where the server lets you choose who sees a value, as DSpace 10 does for the email and the birth date of a person, `v`
  chooses it: everyone, or only administrators and a few others. The fewest people see a new value until you say otherwise.
- When you add one, type part of the name of the field to choose it from the ones that the repository has.
- Each change is saved at once. If someone else changed the same value while you were writing, nothing is overwritten, and the
  app tells you.
- Values that come from a related item, such as a person, can only be changed there.
- A new text loses the authority of the old one, because it was about the old text. Changing only the language keeps it.

### With the form of a submission
In DSpace 10, **Edit it with the form** opens the item in the same steps and fields of a [submission](submissions.md#fill-it-in),
each with its help and its lists. Some repositories also let people edit this way what they sent, or the page about themselves.

Each change is saved at once, and everyone sees it. The server refuses one that leaves more things missing than before. When the
item has more values than the form has room for, such as its title in another language, the others stay as they are.

## Files
**Files** has all the files of the item, in the groups that DSpace keeps them in. People see the ones in `ORIGINAL`. The others
have what the repository makes or keeps, such as thumbnails and the license.

- `u` adds a file, and shows how far the upload is.
- `enter` on a file downloads it, changes its name and description, makes it the one that opens first, or shows who can open
  it.
- `K` and `J` move it up and down.
- `del` deletes it.
- **Put a new file in its place**, in the menu of the file, keeps its description and its permissions. Only a DSpace 10 that
  allows it in its settings has it.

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

## Versions
A new version of an item is an item of its own, with its address. The old one stays as it is, and the searches only find the
newest. Press `v` on an item that has versions, or choose **Versions** when it has only one.

![The versions of an item](versions.png)

- `a` starts a new version, as a copy that you change and send like any [submission](submissions.md). Readers go on finding the
  one before it until the new one is in the repository. The server takes one at a time.
- `enter` opens a version, or goes on with the one that is not in the repository yet. It also lets you say what is different in
  it, which readers see.
- `del` deletes the item of a version. The others stay.

What you see depends on the server: it can have no versions, let the submitters create them, or show the list only to
administrators.

## Related items
In a repository with [different kinds of item](explore.md#people-projects-and-other-kinds-of-items), **Related items** has the authors, projects and everything else that
is related to one.

![The authors of a publication](relations.png)

- `a` relates it to another item. The app asks how, and only finds the kinds that fit.
- `K` and `J` change the order, such as the one of the authors.
- `del` takes one out. The name of a person is in the publication because they are related, so the app asks whether it stays
  there as text.

## Other collections
An item belongs to one collection, and can appear in others too. It is the same item, with one address.

- **Other collections where it appears**, on an item, shows it in another one with `a` and takes it out with `del`.
- **Items of other collections in it**, on a collection, does the same from the other side.

## The item itself
| Choice | What happens |
| --- | --- |
| Hide it from the searches | Only people with its address find it. *Show it in the searches* undoes it |
| What waits for a decision about it | What [other services and people](integrations.md#quality-assurance) say that could be better |
| Move it to another collection | It goes to another collection where you can submit, with its own permissions or with the ones of the collection |
| Give it a DOI | DSpace [registers it](integrations.md#doi) later |
| Withdraw it | It leaves the repository, but nothing is deleted. *Put it back in the repository* undoes it |
| Delete it | The item and its files are gone. Nobody can bring them back. When other items are related to it, you choose whether they keep what they show of it, such as the name of an author |

The usual searches don't have what was withdrawn or hidden, not even for you. Press `5` and choose **Withdrawn or hidden** to
find it again.

## Communities and collections
Press `3` for the tree, and `e` on a community or a collection.

![A new collection](new-collection.png)

- **New community** and **New collection** ask for its name, descriptions and copyright. Repositories with different kinds of
  item, such as people and projects, also ask for the kind that a new collection has.
- **Edit it** changes the same fields, and **All its metadata** any other.
- **Logo** puts a picture in it, or removes the one that it has. With the [optional pictures](explore.md#thumbnails), it shows in the tree too.
- **What new items start with** has values that every new submission to a collection begins with, such as its publisher. People
  can change them. `a` adds one, and `x` clears them all.
- **Delete it** also deletes everything inside, so the app asks you to type `delete`.
- **Copy items from another repository** fills a collection [through OAI-PMH](integrations.md#copy-items-from-another-repository).
- **Roles** says who [administers, submits, reads and reviews](administration.md#roles-in-a-community-or-a-collection).
