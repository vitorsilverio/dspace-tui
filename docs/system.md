# The system and its processes

The last lists of the administration, which opens with `5`, are about the server itself. Administrators of the repository have
them all. Who administers only a community or a collection has **Processes**, with the ones that they started.

## Processes
![The processes of the server](processes.png)

DSpace has scripts for the work that takes long, and each time that one runs is a process. The list has the newest ones first,
and goes on by itself while something is running. Press `f` and type the name of a script or a state, such as `failed`.

`enter` opens a process. It shows what the script writes, as it writes it, and the files that it made. Press `enter` on a file
to download it. You can leave in the middle: the process goes on, and the app says when it ends.

`a` runs a script. Choose it, and fill in what it asks for. For a file, type its path or press `ctrl+o` to look for it. The app
asks again before the scripts that delete content.

## Export, import and more
Press `e` on an item, a collection or a community, in its own screen or in the tree. When you administer it, the menu also has:

| In the menu | What it does |
| --- | --- |
| Export the metadata to a spreadsheet | Makes a CSV file, with a line for each item and a column for each field |
| Export it with its files | Makes a ZIP file in the Simple Archive Format, which DSpace can import |
| Import items from a ZIP file | Adds the items of such a file to a collection. It only checks the file, unless you say otherwise |
| Run a curation task | Checks the links, the mandatory metadata and other things. Each repository has its own tasks |
| Change who can open its files | Opens or closes the files of all the items in it, now or on a date |

### From a search
Press `e` in the [search](explore.md#search) to do something about what it found:

- **Export all that was found to a spreadsheet** makes the same CSV file, only with these items. DSpace 9 and later write the
  first 500, unless the settings of the server allow more.
- **Who can open the files of the marked** opens or closes the files of the items that you marked, now or on a date. Press
  `space` to mark one, and `a` to mark the whole page. The marks stay when you go to another page, and `x` takes them off.

### Change many items at once
1. Export the metadata, and download the file.
2. Change it in a spreadsheet. Keep the `id` column, which says what each line is about.
3. In **Processes**, press `a` and choose `metadata-import`. With `-v`, it only says what would change.
4. Run it again without `-v`.

## Health
![The parts of the server](health.png)

Whether each part of the server works, such as the database and the index of the search. What is wrong comes first. Press
`enter` to see everything that the server says about a part.

## Alert for everyone
A message at the top of the site, such as a warning about maintenance, with a time to count down to. It is also on the home
page of this app. DSpace has only one, so `a` changes the one that is there. To take it away, choose not to show it.

## Texts of the site
![What the pages of the site say](texts.png)

What the pages of the web interface say: the header and the news of the home page, the footer, and the agreement that people
accept to use it. Press `enter` on one to see it in each language, `a` to write it in another one, and `del` to take one out.
Without any, DSpace shows the text that it comes with. Before DSpace 10, only the agreement is here.

People who accepted the agreement don't see it again when it changes. The app asks whether everyone has to accept the new one.

## Audit
What was done to the content, when and by whom. To see only what was done to one thing, press `f` and paste its uuid.

It is here when the server keeps it, which needs DSpace 10 with `audit.enabled = true`.

## Reports
The items that may need some care, such as the ones without files, without a license, or with a file that not everyone can
open. `enter` shows how many there are in each collection, and then which ones. The server looks at every item, so this can
take long in a big repository.

They are here when the server has them on, which needs DSpace 8 or later with `contentreport.enable = true`.

## Statistics
![The statistics of an item](statistics.png)

Press `t` on the home page, on an item, or on a community or collection of the tree. It shows the visits of each month, the
downloads, and where they come from, when the server knows it. On the home page, it shows the items that are visited most.

This one needs no login in many repositories.
