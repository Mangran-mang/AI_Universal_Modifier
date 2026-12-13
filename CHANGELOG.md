# Changelog

**English** · [简体中文](CHANGELOG.zh-CN.md)

The project follows [Semantic Versioning](https://semver.org/) and uses the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format. The [Chinese changelog](CHANGELOG.zh-CN.md) includes additional implementation notes for earlier versions.

## [Unreleased]

## [0.4.0] - 2026-12-13

### Changed

- The desktop interface and computation now run in separate processes. A persistent worker handles model calls, tools, and modifier verification. If the worker exits unexpectedly, the next action starts a fresh worker without replaying the interrupted request.
- The live activity view caches path geometry, limits repaints, and adjusts visual density to reduce stutter under load.
- The repository now opens in English, with Chinese versions of the README, compatibility report, contribution guide, and changelog.

### Fixed

- Persistent mode rejects temporary and expired modifiers. If no reusable rule is available, the assistant explains the limitation. Memory rules still require checks on two independent game launches.
- The file confirmation integration test now handles Windows short and long paths to the same temporary file.

### Added

- An offline stress test measures Qt paint frequency and frame intervals during simulated computation.

## [0.3.0] - 2026-12-13

### Added

- A live view of tool activity, animated file paths, adjustable tracks, and a review of the last turn. You can collapse the view, disable animation, or stop the current turn.
- Search across games, installation folders, and recent messages. Older sessions load on demand. Deleting a session leaves game files and backups intact.
- A modifier picker with rename, delete, and per-entry input drafts. Switching entries releases the active lock.
- Backup and restore for supported saves, configuration, and SQLite databases. The app checks file integrity and saves the current version before restoration.
- Per-turn timing, tool counts, provider-reported token usage, model settings, persistent preferences, and saved task progress.

### Changed

- AI file edits require confirmation. Cancelling stops further file requests for the turn. One-time mode blocks AI file writes.
- Web search is opt-in. Prior results are ranked by relevance, version, and verification history. Tool budgets reset each turn.
- Interrupted work is recorded as incomplete. The next turn receives the previous task state and tool summaries.

### Fixed

- Improved input method handling, narrow-window chat layout, waiting timers, Windows backup paths, and handling of incomplete tool results.

## [0.2.0] - 2026-12-05

### Added

- Expanded support to six methods, including Unity asset bundles, official mods, and SQLite. The app inspects the game before choosing a method.
- Added value locks, resumable searches, write history, failure records, and support for 8-bit unsigned and 16-bit signed integers.
- Introduced a standalone Windows build and automated releases from version tags.

### Changed

- Repeated failures trigger a change of approach. Players can report values from normal play.
- Asset edits use the original backup as a baseline. Mod installation and removal check ownership.

### Fixed

- Corrected process selection, Qt crashes, open file handles, save discovery performance, pointer search performance, and migration of older asset backups.

### Verification

- Tested starting gold and in-run gold in *Meme Mayhem* 0.24.47. A player confirmed a gold change in *Balatro*. Cross-restart verification for *Balatro* remains incomplete.

## [0.1.0] - 2026-11-28

Initial desktop release with chat, memory search, modifier creation and readback, reusable memory rules, a *Balatro* adapter, game identity checks, write auditing, and tool budgets.
