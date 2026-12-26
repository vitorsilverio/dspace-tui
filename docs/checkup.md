# Metadata check-up

What is missing or wrong in the metadata of the items, and a way to correct many at once. It is for administrators of the
repository. Press `5` and choose **Metadata check-up**, for everything or for a community. For a collection, press `e` on it in
the tree and choose **Check its metadata**.

![What is missing and what is wrong in a community](checkup.png)

## What is missing
The first part comes at once, because the server counts it: the items without an author, a date, a subject, an abstract, a
license, a file and others. `enter` shows which ones they are. People, projects and journals don't count, because they have
other fields.

**Dates out of the search** has the items with a date that the server doesn't understand. One year such as `0202` is enough to
spoil the chart and the filter of dates of the whole repository.

## What is wrong
For the rest, the app has to read the items. Choose **Read the items to find more**. It takes some minutes in a large
repository, and `p` pauses it. What it finds is there while it reads, and stays until you close the app.

| It finds | Such as | It suggests |
| --- | --- | --- |
| Extra spaces and invisible characters | `On  light` | `On light` |
| Broken accents | `CiÃªncia` | `Ciência` |
| Codes of HTML | `Black &amp; white` | `Black & white` |
| Dates that are wrong | `[2019]`, `31/05/2019` | `2019`, `2019-05-31` |
| DOIs that lead nowhere | `http://dx.doi.org/10.1234/abc` | `https://doi.org/10.1234/abc` |
| ISSNs that can't be true | `03785955` | `0378-5955` |
| ISBNs that can't be true | One with a wrong digit | Nothing |
| Repeated values | The same subject twice | To keep the first one |
| Empty values | A field with nothing in it | To take it away |

It only suggests what has one right answer. `03/04/2019` has none, because it can be of March or of April.

**How much each field is used** has every field, with how many items have it.

**Items that may be the same** has a [page of its own](repeated.md).

## Correct them
![The dates that are wrong, with what they should be](checkup-dates.png)

1. Look at each value, before and after. A `·` is in the place of a space or of a character that nobody sees.
2. Mark the right ones with `space`, or all of them with `a`.
3. Where there is no suggestion, or to have another one, press `e` and write it.
4. Press `ctrl+s`. The app says how many values change, and asks before it does anything.

It corrects one item at a time. `p` stops after the one that it is doing, and the marks of the others stay. When someone else
changed a value meanwhile, it stays as it is, and the app says so.

`d` saves the list to a CSV file, to work on it with other people.

## Undo it
Under **Changes that you made from this computer**, press `enter` on a change to put back what the items had. An item that
someone changed after stays as it is.

What they had is in files on your computer, in the data folder of your user: `~/.local/share/dspace-tui/changes` on Linux,
`~/Library/Application Support/dspace-tui/changes` on macOS and `AppData\Local\dspace-tui\changes` on Windows. Without them
there is nothing to undo.
