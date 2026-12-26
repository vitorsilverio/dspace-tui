---
name: add-screen
description: Add a screen or a new part to dspace-tui, from finding out what DSpace has to the tests and the pictures. Use it for anything new that people see or do in the app, or to change a lot in a screen that exists.
---

# Add a screen

Read `AGENTS.md` first. These are the steps in order.

## 1. See what the web interface does
```
git clone --quiet --depth 1 https://github.com/DSpace/dspace-angular /tmp/dspace-angular
```
- `src/app/app-routes.ts` and `src/app/admin/admin-routes.ts` lead to the page.
- `src/app/shared/menu/providers` has each entry of the menu, with the features (`FeatureID`) that a user needs to see it.
- `src/assets/i18n/en.json5` has the names that DSpace users know.

Write down what a person does there, not how the page looks. A terminal has less room and a keyboard, so the best screen is
often another one.

## 2. See what dspace-client has
Look in its [reference](https://vitorsilverio.github.io/dspace-client/), and check that the version in `pyproject.toml` has
the methods. If something is missing, stop there and say what it is: the app doesn't call the REST API by itself.

## 3. Try it on a real server
Start the DSpace in `tests/docker` as the README says, and call those methods. Look at what can be missing or null, at how
long it takes, and at what a user without permission gets.

## 4. Write it
- A new screen gets a new module, and starts from `ServerScreen`.
- Ask the server with `fill`, or with `self.app.ask` when no widget waits for the answer, in a worker started with `start`.
  What changes something goes through `self.app.change`.
- Think of the five states: loading, loading again, empty, error and full.
- Put its keys in `BINDINGS`, and check that they mean the same as on the other screens.

## 5. Test it
1. Unit: add the answers of the real server to `tests/conftest.py`, and test with the keys that a person presses. Include an
   empty answer, an error, and a user who may not do it.
2. Server: in `tests/test_server.py`, do the same on the disposable DSpace. Run it with `DSPACE_VERSION=dspace-7_x` and with
   `dspace-10_x`. The CI runs all the versions.
3. Demo: in `tests/test_demo.py`, only if it reads.

## 6. Look at it
Run the app inside a test at 80x24 and at 160x45, and save a picture at the state that you want to see:
```python
async with terminal("localhost:8080/server", size=(160, 45)) as here:
    await here.press("2")
    here.app.save_screenshot("screen.svg", path="/tmp")
```
Open the picture and check it: text that is cut, boxes that don't line up, colors that are hard to read. Then do it again
with a light theme (`here.app.theme = "textual-light"`).

## 7. Explain it
Add it to the page of `docs` where a person would look for it, and its keys to `docs/keys.md`.

## 8. Open the pull request
Say what a person can do now, show the pictures, and list what the web interface has that was left out and why.
