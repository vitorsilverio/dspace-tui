# Problems and answers

## "There is no DSpace 7 or later at this address"
The app needs the REST API that DSpace has since version 7. Open the address in a browser to see whether the site works. If the
REST API has an address of its own, type that one, such as `api.repository.example.org/server`.

## "The login in the browser needs one more part"
Install it with the browser part, as in [Your account](account.md#log-in). It uses the Chrome of your computer.

## I can't see a tab, a key or an item
The repository decides what each account may do. Press `l` to see what yours may, and ask the administrators of the repository
if something is missing.

## A file is not where I expect it
Files go to the downloads folder of your system, or to the folder where you started the app when there is none. A number is
added to the name when there is already a file with it.

## The colors or the lines look wrong
The app needs a terminal with many colors and a font with box characters. Windows Terminal, iTerm2, kitty, GNOME Terminal and
Konsole work. Press `ctrl+p` and look for *theme* to try others, also light ones.

A window of 80 columns by 24 lines is enough. Some boxes only appear in a larger one.

## I don't want anything to move
What is loading has a light that passes over it, and numbers and bars grow when they arrive. On a slow connection to another
computer, or if you prefer a still screen, start the app like this:
```
TEXTUAL_ANIMATIONS=none dspace-tui
```
In PowerShell, run `$env:TEXTUAL_ANIMATIONS = "none"` first.

## `ctrl+s` freezes the terminal
An old setting of some terminals uses it to stop the output. The app turns that off, but a program around it, such as `screen`,
can have it on. Press `ctrl+q` to go on, and run `stty -ixon` before.

## Something else
Open an [issue](https://github.com/vitorsilverio/dspace-tui/issues) with the version of the app (`dspace-tui --version`) and of
DSpace, which is at the top of the screen. Don't paste passwords or tokens.
