# Repeated items

The same publication is often in a repository twice: imported from two places, or sent by two of its authors. The
[metadata check-up](checkup.md) finds these items, and makes one of them, without deleting anything.

## Find them
Press `5`, choose **Metadata check-up** for everything or for a community, and read the items. Then open **Items that may be the
same**. The app puts together the items of the same kind that have:

- the same DOI, in any way of writing it, or
- the same title, author and year. Accents, capitals and punctuation don't count, and neither does the first name of the author.

Two items with different DOIs are not the same, even when the title is. A title alone is not enough either, because there can be
many with the title *Editorial*.

![The items that may be the same](repeated.png)

When they are different, press `del`: they don't show up again on this computer. `u` undoes that. `d` saves the list to a CSV
file.

## Choose the one that stays
Press `enter` on a group. The items with the most files and metadata come first, and the right side has what only that one has.
`enter` opens an item to see it whole. Press `e` on the one that stays.

![What goes from one item to the other](repeated-join.png)

The app shows what the other items have that this one doesn't, already marked:

- **Metadata:** the fields that this one doesn't have, and more subjects and identifiers. Another title, author or date starts
  without the mark, because it is most often only another way of writing the same.
- **Files:** the ones with other contents. A file that not everyone can open doesn't go, because in the other item it could be
  open to all. Bring it by hand, with the right permissions.
- **Collections:** where the others are, so that the item is still there for who looks for it in them.

`enter` marks or unmarks a line. The right side always says what will happen.

## Join them
Press `ctrl+s` and choose what people find at the old address:

- **A page with the address of the one that stays.** The old item goes out of the searches, and the address in its metadata is now
  the new one. Who opens an old link finds its page, and one click takes them to the other. The web interface also says there that
  the item is not in the searches. You can also write something for
  them, such as *This work is now in another page*. The app remembers it for the next groups.
- **Only that the item was withdrawn.** DSpace shows nothing else of a withdrawn item to the readers, not even where the other
  one is.

![What the old address shows](repeated-address.png)

After a question, the app brings what is marked, and only then takes the other items out of the way. It doesn't delete them. When
something goes wrong, it stops, so an item only goes away when all that you marked is in the other one.

The search finds the item that stays by its old address too, because it is in `dc.relation.replaces`. The old item has the new one
in `dc.relation.isreplacedby`.

Some things don't go with it:

- The old address doesn't jump to the new one by itself. A handle belongs to one item, and the REST API of DSpace has no way to
  give it to another.
- The visits and downloads stay with the old item. So do its files, for who has their links. Withdraw it when nobody should open
  them.
- A DOI that the repository registered still leads to the old address. Change it where it is registered.
- The people, projects and other items that are related to it. The [item](explore.md) shows them before you choose.

## Undo it
Back in the check-up, under **Changes that you made from this computer**, press `enter` on **Joined** and the title. The old item
is again as it was, and the other one loses what it got, even when someone changed other things in it meanwhile.
