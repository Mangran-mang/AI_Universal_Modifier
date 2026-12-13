# Contributing to AI Universal Modifier

**English** · [简体中文](CONTRIBUTING.zh-CN.md)

We welcome tested game adapters, save and configuration support, official mod integrations, performance improvements, UI fixes, and documentation. A reproducible failure report is valuable too. Please describe the game version, the field you tried to change, the expected result, and what happened during play.

## Project boundaries

- Keep changes within local single-player use. The project excludes multiplayer features, anti-cheat bypasses, injection, and code hooks.
- Preserve current-value checks and readback after writes. Only successful independent restart checks may mark a rule as stable.
- Keep third-party trainers and code with unclear provenance or licensing out of the repository.
- Report the level of evidence for each feature. Distinguish unit tests, controlled processes, and tests in a specific game version.

## Set up and test

Follow the [Windows setup instructions](README.md#run-from-source). Run the full suite before making changes and again before submitting them.

```powershell
.\.venv\Scripts\python.exe .\run_tests.py
```

Integration tests create their own child processes. You can run the suite without a game installed. CI tests Windows with Python 3.12 and 3.13.

## Project structure

All layers live under `src/universal_modifier/`.

| Directory | Responsibility and dependencies |
| --- | --- |
| `domain/` | Models and ports. Use only the standard library. |
| `application/` | Use cases that depend on the domain. |
| `infrastructure/` | Implements ports and integrates third-party libraries. |
| `ui/` | Calls application use cases. Keep infrastructure imports out of this layer. |
| `bootstrap/` | Assembles concrete implementations and connects the layers. |

When the UI needs a new operation, expose a use case in the application layer.

## Add a game adapter

1. Add a module under `infrastructure/game/locator/` implementing the `GameAdapter` protocol from `domain/ports/game_adapter.py`.
2. Declare the adapter ID, executable names, fields, and verified executable fingerprints in its descriptor. Leave `verified_fingerprints` empty for unverified builds.
3. Return `UNSUPPORTED` from `support()` on a version mismatch. Raise an error if `locate()` cannot resolve a field reliably.
4. Register the adapter in `build_adapter_registry()` in `bootstrap/tool_container.py`.
5. Test matching versions, mismatched versions, and unsupported fields. Add the game version, field, verification method, and results to [Compatibility](COMPATIBILITY.md).

## Before submitting

Use a short commit subject with a type such as `feat`, `fix`, `docs`, or `test`. Existing history uses Chinese subjects. Check the staged diff for API keys, chat history, local paths, game saves, and raw scan data. Review screenshots, fixtures, and log excerpts too. Keep `data/`, `build/`, `dist/`, and generated spec files out of commits.

## Releases

Maintainers update the project version, lockfile, and changelog, then push a `v`-prefixed version tag on the tested commit. The [release workflow](.github/workflows/release.yml) tests the tagged source, builds the Windows executable, and publishes the ZIP on GitHub Releases. A failed test stops publication. The build artifact is also available in Actions for seven days.
