---
name: update-angular
description: Follow what is new in dspace-angular, the web interface of DSpace. Use it when the issue "The web interface of DSpace changed" is open, when a new DSpace version comes out, when a planned function is done, or when someone asks what the web interface has and this app doesn't.
---

# Follow the web interface

Everything that dspace-angular can do has a place in this app. `.github/dspace-angular.toml` has the list, with the commit
that it was made from. Each function has one of these:
- `where`: it is here, and this is where.
- `version`: it is still to come, in this version.
- `reason`: it stays out, and this is why. Only what needs a link of an email, or makes no sense in a terminal, stays out.

A weekly workflow compares the commit with the newest one. It looks at pages, menus, permissions, steps of a submission and
folders, so it says nothing about what changes inside of them.

## 1. See what changed
```
git init --quiet /tmp/angular
git -C /tmp/angular fetch --quiet --depth 1 https://github.com/DSpace/dspace-angular \
  "$(sed -n 's/^commit = "\(.*\)"$/\1/p' .github/dspace-angular.toml)" "+refs/heads/dspace-*_x:refs/remotes/origin/dspace-*_x"
python scripts/check_angular.py /tmp/angular
```
Read the code of each new thing in the clone, to know what it does, who may do it and which requests it sends.

## 2. Find its place in the list
- **It is part of a function that is there:** add it to its `signs`.
- **It is something new to do:** add a function with a `version`, and tell the maintainer. If dspace-client has no method for
  it, say which one is missing.
- **It has nothing to do in a terminal:** put it in one of the functions with a `reason`, or in a new one. The maintainer
  decides that, not you.
- **It is gone:** take it out of `signs`. Keep what this app does while an older DSpace still has it.

Rule number one stays above all of this: only through the REST API, without a change in the server.

## 3. Record it
Put the new `branch` and `commit` in the file, and write the page of the documentation again:
```
python scripts/check_angular.py /tmp/angular --check
python scripts/check_angular.py --page > docs/compared.md
```
Do this also when a function is done: change its `version` to `where`. The tests don't let a version out with something that
is still planned for it. Close the issue with `Closes #<number>`.
