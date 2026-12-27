# Submissions

Press `4` after you [log in](account.md). **Your submissions** has all of them, with where each one is:

| State | What it means |
| --- | --- |
| ○ Not sent, 3 missing | You have not finished it. Only you see it |
| ○ Ready to send | Nothing is missing |
| ◔ In review | It waits for a reviewer, and you can't change it |
| ✓ In the repository | Everybody who may see the collection can find it |

## Start one
Press `a`, type part of the name of the collection, and choose it. Only the collections where you may submit are there. If the
key is not there, your account may not submit to any.

Press `i` to start from something that has the metadata already:

- **A file of this computer:** DSpace reads the metadata in formats such as BibTeX, RIS, EndNote and CSV, when there is one
  publication in the file. Any other file, such as a PDF, goes into the submission.
- **Another service,** such as Crossref, PubMed or ORCID. Choose one, type a title, a name or an identifier, and press `enter`.
  The server of your repository asks the service, and some of them need a key that its administrators have.

![A publication that Crossref found](import.png)

## Fill it in
![A submission](submission.png)

The form has the steps and fields that the repository chose for that collection. A `*` marks what is mandatory, and `✕` what is
still missing or wrong. **Help** explains the field with the cursor.

Press `enter` on a field to fill it in. Each field is saved when you leave its window with `ctrl+s`, so you can stop at any time
and go on another day, here or in the web interface.

- **Fields with many values,** such as authors, have one in each line.
- **Identifiers** need their kind first, such as `ISSN: 1234-5678`.
- **Dates** can be a year, a month or a day: `2026`, `2026-05` or `2026-05-31`.
- **Lists** show what you may choose. Type to find a value. When you can choose many, `enter` marks each one.
- **Suggestions** come as you type, when the repository has a vocabulary for the field. Press `tab` to go to them.

### People and other items
In a repository with [different kinds of item](explore.md#people-projects-and-other-kinds-of-items), some fields take items.
Press `ctrl+l` in the field to find one, such as an author who has a page. It goes in a line of its own, beside the names that
you write.

![An author who is in the repository](authors.png)

The order of the lines is the order of the authors. Take a line out, and the item is not related any more. Changing the name in
the line makes it plain text.

### Who sees a value
Where the repository lets you choose who sees a value, such as the email of a person, only a few people see it until you say
otherwise. Press `v` on the field to choose.

### Fields with others inside
![An editor and where they work](groups.png)

Since DSpace 10, a field can have others inside, such as the editors with where each one works. Press `enter` on the field, and
then on **+ Add one** or on one that is there. Fill in what you know of it and press `ctrl+s` to go back to the list, where
`shift+up` and `shift+down` change the order and `del` takes one out. The list goes to the server when you press `ctrl+s` there.

## Add files
Press `u` and type the path of the file, or choose it in the tree. Then press `enter` on a file to describe it, choose which one
opens first, or say who can open it: everyone, everyone from a day on (an embargo), everyone until a day, or only
administrators. The repository decides which of these it offers. `del` removes a file.

## Ask for a review of someone else
Some repositories work with [services that review articles](integrations.md#coar-notify). In **Requests to other services**,
press `enter` and choose who gets the request when the item is in the repository. Choosing one again takes it out.

## A license for the readers
Some repositories ask for a **Creative Commons license**, which says what others may do with your work. Press `enter` on it,
choose one and answer the questions. The same key changes it, or takes it out.

## What the publisher allows
When you write the ISSN of the journal, some repositories ask [Open Policy Finder](https://openpolicyfinder.jisc.ac.uk/) what
its publisher allows. **Policies of the publisher** has a line for each version of the article, with when and where it can be
open. The conditions and the license are in **Help**.

## An address that is easy to remember
In DSpace 10, a repository can let you choose the end of the address of the page, such as `jane-doe` for a person. It can have
letters, digits, `-` and `_`. When you change it later, in the form of the item, the old address goes on working until you take
it out with `del`.

## Send it
Read the license of the repository and grant it, if it asks for one, and press `ctrl+s`. The item goes to a
[review](reviews.md), or straight into the repository when the collection has none.

If a reviewer sends it back, it is not sent again, and the reason is beside the form. Correct it and press `ctrl+s`.

## Move it to another collection
Press `m` in the form and choose the collection. What you wrote stays, but the form of the other collection can have other
fields.

## The ones that you follow
An administrator can let a group follow the submission of someone, to see it or to help with it. The people of the group have it
in **Submissions that you follow**, until it is sent. Some versions of DSpace 10 don't show it to them.

## Delete one
Press `del` on a submission that you have not sent. Its files go with it, and there is no way to get them back.

## Only in the web interface
A repository can have steps of its own, which this app doesn't know, and they are marked like this. The submission is the same
one, so you can do that part there and come back.
