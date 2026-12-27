# Explore

None of this needs a login. What you see is what the repository shows to everyone, and more after you
[log in](account.md).

## Open a repository
```
dspace-tui demo.dspace.org
```
The address can be the one of the web interface or of the REST API, and `https://` is optional. Without an address, the app
asks for one and lists the repositories that you used before. Press `c` to go to another one.

## Home
![The home page](home.png)

The first screen shows how much there is in the repository, how many items it has from each period, and the most recent
submissions. The authors, subjects and dates at the side are links: press `enter` on one to search for its items.

### About the repository
Press `i` for its version, its addresses and the user agreement. The privacy statement is only in the web interface, and the app
says where. **Write to the repository** sends a
message to who takes care of it, also without a login. It is only there when the repository has an address for these messages.

### Items with a wrong date
![The last 100 years, and the key for the wrong dates](dates.png)

One item from the year 25 or 9999 is enough for DSpace to give no useful periods for all the others. The chart then shows the
last 100 years, and `w` searches for the items to correct: the ones with a year before 1500 or in the future, and the ones
with a date that DSpace can't read, such as `[1998]`.

Press `r` on any screen to ask the repository again. What was there stays until the answer comes, with a light on the border of
the box. If you prefer a still screen, [nothing has to move](help.md#i-dont-want-anything-to-move).

![The home page, the search and the communities while they load](loading.gif)

## Search
![The search](search.png)

Press `/` from anywhere, type some words and press `enter`.

- **Narrow by** has the filters that this repository has, with how many items each one leaves. Press `enter` to use one, and
  again on it, at the top, to take it off. **more…** brings more values.
- `f` searches in one field, such as a title that has a word or an author that is not someone.
- `w` chooses what to find: items, communities and collections, or everything.
- `s` changes the order, and `x` takes off every filter.
- `n` and `p` go to the next and previous pages.

The words follow the search of DSpace, so `"coffee yields"` finds the exact words, and `coffee AND bees` needs both.

Administrators have `e` for [what was found](system.md#from-a-search).

### Go to an address
Press `g` from anywhere, and type a handle, a DOI or the uuid of an item, a community or a collection. A whole address works
too, such as the one of a page of the web interface.

## Browse from A to Z
![The authors, and the items of one of them](browse.png)

Press `b` on the home page or in the search, and choose a list: the authors, the subjects, the titles, the dates or any other
that the repository has. In the tree of communities, `b` has only what is inside the one with the cursor.

- `enter` on an author or a subject goes to the items of each, and `escape` comes back.
- `f` goes to what starts with some letters, or to a year in the dates.
- `s` turns the order around, and `n` and `p` go to the next and previous pages.
- The subject categories are a tree. `space` opens and closes each one.

## Communities and collections
![The communities](communities.png)

Press `3` for the whole tree. `space` opens and closes a community, and the right side shows what it is about and its recent
submissions. Press `f` to search only inside the one with the cursor.

## Items and files
Press `enter` on an item to open it.

- `m` shows all its metadata, and not only what people usually read.
- `d` downloads the file with the cursor to your downloads folder. It never replaces a file that is there, and it goes on if
  you leave the item.
- When a file is not open to you, `enter` asks for a copy, of that file or of all of them. Who takes care of the item gets an
  email, and the answer comes to yours. Not every repository takes these requests.
- `t` shows how much it was [visited and downloaded](system.md#statistics).
- `o` opens the page of the item in the browser, and `y` copies its address.

### People, projects and other kinds of items
![A person, with the publications and the organization that are related to them](person-item.png)

Some repositories also have people, organizations, projects or journals as items. Each item then says what kind it is, in the
lists and at the top of its page, and the home page has how many there are of each.

- **Related items** has what is related to the item, such as the authors of a publication or the publications of a person.
  Press `enter` on one to open it, and `escape` to go back. **All…** opens a search in only those items.
- A value with a line under it comes from another item, or leads to one. Click on it to open that item. It is in the related
  items too, for the keyboard.
- In the search, choose a kind under **Kind of item** to have the filters and orders that the repository has for it, such as
  the last name of people.

![A publication, where two of the authors are items too](publication.png)

### Thumbnails
![An item with its thumbnail](thumbnail.png)

Install the part that draws them, which needs Python 3.12 or later, together with the one for the [login in the browser](account.md#log-in) if you use it:
```
pipx install --force "dspace-tui[browser,images]"
```
Without this part, the first item with a thumbnail says how to install it.

The terminal decides how they look. kitty, WezTerm, iTerm2, Konsole, foot, Windows Terminal, the terminal of Visual Studio Code
and xterm show the picture itself. The others, such as GNOME Terminal, show colored blocks. Inside tmux it depends on how tmux
was set up.
