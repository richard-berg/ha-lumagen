# Cross-Repo Rules (Lumagen Stack)

Three sibling repos work together. This file restates the rules that span them, so they stay consistent when work touches more than one.

```
esphome-lumagen   →   aiolumagen   →   ha-lumagen
  (firmware)         (library)        (HA integration)
```

**Naming note:** the library was formerly `pylumagen`, renamed to avoid a collision with an unrelated `pylumagen` package already published on PyPI. The rename covered everything — GitHub repo, clone path, distribution name and import name are all `aiolumagen`. A surviving `pylumagen` reference anywhere in these repos is stale; the only correct use of the old name is describing the rename itself.

## GitHub Repositories (canonical vs stale)

Canonical: **`richard-berg/ha-lumagen`** (this checkout's `origin`; a fork of `frankrosano/ha-lumagen`). The library is **`richard-berg/aiolumagen`** (`../aiolumagen`).

- **All GitHub I/O targets `richard-berg/...`.** Issues, PRs, releases, workflow runs, labels, `gh issue`/`gh pr`/`gh release` — every one of them, with `--repo richard-berg/ha-lumagen` (or `richard-berg/aiolumagen`) passed explicitly. Do not rely on `gh`'s default repo resolution: this checkout has an `upstream` remote pointing at the old parent, and an unscoped `gh issue list` here silently returns an empty list instead of the real issues.
- **`frankrosano/ha-lumagen` is read-only history that may be abandoned.** Don't file issues or PRs there, don't bump anything there, don't treat its state as truth. Its older `/aiolumagen` repo has the same status.
- **Nothing under `frankrosano` is on PyPI, and `aiolumagen` is not on PyPI at all yet** (tracked by issue #1). So `manifest.json`'s `aiolumagen==<version>` requirement is aspirational until that issue closes: end-user installs stay broken and local dev works only through the `[tool.uv.sources]` path override. Do not describe the integration as installable-from-PyPI in docs, and do not "verify" a fix by installing it from the index.
- **A stale `frankrosano/...` URL is a bug.** Badges, README links, `manifest.json` (`documentation`, `issue_tracker`, `codeowners`), workflow files, and steering docs still carry several. Fix any you touch to `richard-berg/...`; don't copy new ones.

## Commits, Issues, and Closing Them

- **A commit that finishes an issue must say so in its message body:** `Fixes #2`, `Closes #2`, or `Resolves #2`, on its own line. GitHub only reads these at push time — a commit pushed without the trailer never closes the issue, however complete the work is, and editing the issue later is manual cleanup. Use the keyword in the commit that delivers the fix, not in a follow-up.
- **`Refs #N`** on related-but-not-completing work: links the timeline, closes nothing.
- **Don't rely on the PR body or the branch name** to do the closing when commits land directly on `main` (the usual workflow in these repos). PR-description keywords only close on merge; direct pushes need the trailer.
- **Verify after pushing, don't assume:** `gh issue view <n> --repo richard-berg/ha-lumagen --json state,closedAt`. Anything you meant to close must read `CLOSED`.
- **If you forgot the trailer, repair it manually:** comment with the full commit SHA, a one-line summary of what landed, and the acceptance criteria it satisfies; then `gh issue close <n> --repo richard-berg/ha-lumagen --reason completed`. Note the limit: a SHA in a comment creates a hyperlink, but GitHub's "referenced this issue from commit" cross-reference comes only from the commit-message trailer — so the trailer is the thing to get right the first time.

## Boundary Enforcement (the most important rules)

- **`aiolumagen` has zero `homeassistant` imports.** Not in tests, not in helpers, not anywhere. HA-shaped concerns surface via documented `LumagenError` subclasses; the integration translates them.
- **`ha-lumagen` has zero protocol parsing.** No `!` scans, no `ZQ` formatting, no CSV splits in `coordinator.py`/`button.py`/etc. If you'd need to read `Tip0011` to write a line of code in this repo, that line belongs in `aiolumagen`.
- **`esphome-lumagen` has zero Lumagen-specific logic.** It's a serial bridge. The only Lumagen-aware values in the YAML are the startup baud rate (9600 8N1) and the FT232R's VID/PID (implied by `type: ft232`) — everything else (commands, responses, state) is `aiolumagen`'s job. Its `buffer_size` / `flush_timeout` settings are tuned for bulk firmware transfer, which is flow control rather than protocol, so the boundary still holds.

If you violate one of these, stop and move the code.

## API Contract

- **`aiolumagen.__init__`'s `__all__` is the public surface.** Anything re-exported is a contract with `ha-lumagen`. Renaming or removing one is a breaking change and needs a coordinated PR.
- **`LumagenState` field shape is part of the contract.** Adding fields is non-breaking (defaults to `None`). Renaming or retyping a field requires matching changes in `ha-lumagen`'s entities and translations.
- **Enum values are part of the contract.** `Colorspace.REC_709`, `HdrStatus.HDR10`, etc. — `ha-lumagen` may match against them by identity.

## Change Ordering

1. **`aiolumagen` first.** Add the API + tests, then merge.
2. **`ha-lumagen` second.** Once the `aiolumagen` release is on PyPI, bump the `aiolumagen==<version>` pin in `manifest.json`, update consumers, ship. (A temporary `aiolumagen@git+https://github.com/richard-berg/aiolumagen.git@<sha>` pin is fine while testing an unreleased commit, but never release the integration with one — Home Assistant's docs require PyPI requirements.)
3. **`esphome-lumagen` rarely changes** in lockstep with the others — it ships the wire, not the protocol.

Don't introduce dead API in `aiolumagen` "for `ha-lumagen` to consume later." Ship features in the order users see them.

## Version Coordination

- `aiolumagen`'s version lives in **two places**: `pyproject.toml`'s `version =` and `src/aiolumagen/__init__.py`'s `__version__`. Keep them in sync.
- `ha-lumagen`'s `manifest.json` `version` is the Marketplace/HACS-visible release; bump it when the integration's behavior or requirements change (not just because aiolumagen did). It must equal the tag of the GitHub release that ships it.
- `ha-lumagen`'s `manifest.json` `requirements` line pins `aiolumagen==<version>` from PyPI. `aiolumagen` publishes to PyPI by pushing a `v<version>` tag (the `Publish` workflow checks the tag against both version strings) — but **nothing has been published yet** (issue #1), so today that pin is a placeholder and the version there is not resolvable.
- Both repos' GitHub releases and tags live under `richard-berg/...`; a `gh release` or tag push aimed at `frankrosano` does nothing useful.

## Where Bugs File

| Symptom | Likely repo |
|---|---|
| Wrong value parsed from a Lumagen response | `aiolumagen` (`protocol.py` / `state.py`) |
| State stops updating; reconnect storm | `aiolumagen` (`client.py`) |
| Entity shows wrong icon / device class / unit | `ha-lumagen` |
| Config flow can't find the serial port | `ha-lumagen` (or HA's `usb` integration upstream) |
| Bytes never reach the Lumagen / no serial response | `esphome-lumagen` — check USB enumeration, and its log for `Output pool full` |
| Connection drops over the network | usually `serialx` (upstream); occasionally `esphome-lumagen` (Ethernet) |

## Testing Strategy (per repo)

| Repo | Approach |
|---|---|
| `aiolumagen` | Pure-protocol tests fed with recorded byte streams. No serial port, no network. `uv run pytest`. |
| `ha-lumagen` | `pytest-homeassistant-custom-component` with a mocked `LumagenClient`. Test HA wiring, not protocol behavior (already covered upstream). |
| `esphome-lumagen` | `./build.sh config` for YAML validation. Manual smoke test on hardware — no automated tests today. |

## Shared Python Conventions (`aiolumagen` + `ha-lumagen`)

- Python **3.14+**.
- `from __future__ import annotations` at the top of every module.
- Ruff: `line-length = 100`, `target-version = "py314"`.
- Pytest: `asyncio_mode = "auto"`, `addopts = "-ra --strict-markers --strict-config"`.
- Mypy: `aiolumagen` is strict; `ha-lumagen` is not (HA stubs aren't strict-clean yet).

## Local Development Wiring

- `ha-lumagen/pyproject.toml` overrides the manifest's PyPI pin via `[tool.uv.sources]` to point at the sibling `../aiolumagen` checkout (`editable = true`). Edit `aiolumagen` and the integration sees changes immediately under `uv run pytest`.
- End users would get the PyPI-pinned version from `manifest.json` — once `aiolumagen` is actually published (issue #1). Until then, installs from HACS fail on the missing requirement; say so in docs rather than implying it works.

## Secrets, Ignores

- `esphome-lumagen/secrets.yaml` is gitignored and auto-generated by `build.sh` if missing.
- Reference material — Lumagen, Inc.'s copyrighted PDFs, the Crestron sample, vendor updater EXEs, extracted firmware blobs, flash captures — lives in the **private** `lumagen-research` repo. It was previously a gitignored `esphome-lumagen/References/` folder. All three code repos are public: never copy any of it in, and cite by filename instead.
- `.venv/` and `.esphome/` are build artifacts; gitignored everywhere.

## When In Doubt

If a change could plausibly live in two of the three repos, prefer:

- `aiolumagen` over `ha-lumagen` for anything Lumagen-aware
- `aiolumagen` over `esphome-lumagen` for anything reactive to Lumagen state
- `ha-lumagen` over `aiolumagen` for anything HA-shaped (entity descriptions, translations, config flow)
