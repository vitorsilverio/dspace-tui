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
Press `ctrl+s`. After a question, the app brings what is marked, and only then **withdraws** the other items. It doesn't delete
them. When something goes wrong, it stops, so an item is only withdrawn when all that you marked is in the other one.

Some things don't go with it:

- The old address says that the item was withdrawn. It doesn't lead to the one that stays. DSpace has no way to do that, but each
  of the two has the address of the other in its metadata, in `dc.relation.replaces` and `dc.relation.isreplacedby`.
- To see it again, and decide what to do with it, press `5` and choose **Withdrawn or hidden**.
- The visits and downloads stay with the item that was withdrawn.
- A DOI that the repository registered still leads to the old address. Change it where it is registered.
- The people, projects and other items that are related to it. The [item](explore.md) shows them before you choose.

## Undo it
Back in the check-up, under **Changes that you made from this computer**, press `enter` on **Joined** and the title. The item that
was withdrawn comes back, and the other one loses what it got, even when someone changed other things in it meanwhile.
