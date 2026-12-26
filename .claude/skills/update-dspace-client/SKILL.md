---
name: update-dspace-client
description: Move dspace-tui to a new version of the dspace-client library. Use it when a new dspace-client is on PyPI, when Dependabot proposes it and the checks fail, or when a new part of the app needs methods that only a newer version has.
---

# Use a new version of dspace-client

What works with a 1.x version of the library works with the ones after it, except for the services outside the REST contract.
A 2.0.0 could change methods that exist, so `pyproject.toml` has an upper limit.

## 1. See what changed
Read the [releases](https://github.com/vitorsilverio/dspace-client/releases) between the version in `poetry.lock` and the new
one, and look for a sentence that starts with "When upgrading".

## 2. Change the limits
In `pyproject.toml`, the lower limit is the oldest version that has every method that the app uses, and the upper one is the
next major version. Then:
```
poetry lock
poetry install
```

## 3. Test it
```
poetry run pytest
poetry run pytest -m server
```
The simulated server of the unit tests doesn't notice a library that stopped working on real servers, so don't leave the
second one out.

## 4. Take out what is not needed any more
Search for comments that mention dspace-client. A workaround for something that the new version fixed can go.

## 5. Open the pull request
Say what the new version makes possible. If it needs something on the server that older DSpace versions don't have, say which.
