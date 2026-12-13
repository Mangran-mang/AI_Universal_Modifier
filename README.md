# AI Universal Modifier

<img src="assets/app.png" width="88" align="right" alt="AI Universal Modifier icon">

**English** · [简体中文](README.zh-CN.md)

[![Windows tests](https://github.com/Mangran-mang/AI_Universal_Modifier/actions/workflows/tests.yml/badge.svg)](https://github.com/Mangran-mang/AI_Universal_Modifier/actions/workflows/tests.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)

Create and reuse modifiers for single-player games on Windows. Describe what you want to change, follow the prompts in your game, and check the result in play. You can watch the tools work, review proposed file edits, and restore backups.

**[Download for Windows x64](https://github.com/Mangran-mang/AI_Universal_Modifier/releases/latest)** · [Compatibility](COMPATIBILITY.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

The desktop interface is in **Simplified Chinese**. AI features require an API key for DeepSeek or an OpenAI-compatible provider. The Windows download includes Python.

## Quick start

1. Download the `AI-Universal-Modifier-*-win64.zip` asset from the [latest release](https://github.com/Mangran-mang/AI_Universal_Modifier/releases/latest). Extract the entire archive to a writable folder on Windows 10 or 11.
2. Run `AI万能修改器.exe`. Choose a model and enter your API key when prompted. You can change it later under **Model settings** (模型设置).
3. Click **+** next to **My games** (我的游戏). Select the running game or its installation folder.
4. Describe your goal. For example, “I want a gold modifier I can reuse after restarting the game.” Choose **Create a persistent modifier** (做成持久修改器) when prompted.
5. If asked for a new value, play normally, earn or spend some gold, and report the balance you see. When a modifier is ready, apply it from the right panel. Make a purchase to verify that the game actually uses the new balance.

Back up important saves first. Use this app only for local single-player games that allow modification. Multiplayer, competitive play, anti-cheat bypasses, and server-controlled values are outside its scope.

**Upgrading** — Close the app and extract the new release into a fresh folder. Back up the old `data\` folder and copy it next to the new executable. Keep the bundled `_internal\` folder with its matching executable.

## What carries over after a restart?

| Mode | What happens |
| --- | --- |
| **Create a persistent modifier** (做成持久修改器) | The assistant looks for a reusable rule, a supported file edit, or an official mod. If it can only find a temporary value, it stops and explains the limitation. |
| **Change it once** (只改这一次) | The assistant changes the current value and cannot write game files. The game may still save the new value itself. |

A reusable memory rule lets you **apply a change again**. A game can still reset your balance at the start of a run. If you want every run to start with more gold, ask about the starting amount.

### Verify a memory rule

Try the modifier and confirm its effect. Restart the **game**, click **Verify and restore after restart** (重启后验证并恢复), and enter the current value shown in the game. Repeat on a second independent launch. The app assigns the status from these checks.

| Status in the app | Meaning |
| --- | --- |
| 仅当前进程有效 | Only works until the current game process exits. |
| 等待重启验证 0/2 | A candidate rule is ready for its first restart check. |
| 等待重启验证 1/2 | One independent restart check passed. |
| 持久可用 | Both checks passed. The rule can be reused. |
| 已失效 | The rule no longer matches or the game version changed. |

Use **My modifiers** (我的修改器) to switch between saved entries. **Manage** (管理) lets you rename or delete an entry. Deleting a definition leaves changes already applied to the game in place. Switching games or modifiers releases the current lock. A lock reapplies a value every half second, so a game that recalculates it every frame may override it.

## Supported methods

| Method | Typical use | Evidence and limits |
| --- | --- | --- |
| Memory search | A number visible during play | Results depend on the game. Reusable rules need restart checks. |
| Saves and configuration | Plain-text JSON, INI, or CFG fields | Automated tests. Real-game validation pending. |
| SQLite | Numeric fields or JSON text in a local database | Automated tests. Binary saves need a dedicated adapter. |
| Unity asset bundles | A starting value defined in a bundled script | Starting gold tested in *Meme Mayhem* 0.24.47. |
| Official mods | A game exposes a supported mod API | In-run gold tested in *Meme Mayhem* 0.24.47. |
| Game-specific adapters | A known game or engine data structure | Players have reported success with gold in *Balatro*. Restart verification is incomplete. |

Only one field can be applied at a time. A successful readback alone cannot establish that gameplay changed. See the [compatibility report](COMPATIBILITY.md) for test results and known failures.

## Review and restore file edits

Save and exit the game before editing its files. Check the game, file path, and proposed change before clicking **Confirm this change** (确认本次改动). Cancelling blocks further AI file edits for the rest of the turn.

- **Saves, configuration, and SQLite** — Open **Backup and restore** (备份与恢复), check the path and timestamp, then select **Restore this backup** (恢复这份备份). This replaces the whole file. The app saves a copy of the current version first and stops if integrity checks fail.
- **Asset bundles** — Use the asset restore action. Keep the adjacent `.aium-asset` or `.aium-campaign` backup folder. An unexpected version or checksum can block restoration.
- **Official mods** — Use the uninstall action. Save personal changes first, as uninstalling removes the mod directory and its contents.

Find recent writes and backup paths under **Model settings → Files I changed** (模型设置 → 我改过哪些文件).

## Follow a task

The live view shows tool activity, paths, and results as they arrive. The animation conveys activity rather than a percentage. It makes no extra tool calls.

| Control | Action |
| --- | --- |
| `Esc` or 收起 | Collapse the live view and keep working. |
| 停止 | Cancel the turn and close pending confirmations. Work already in progress may need to finish. Completed writes remain in effect. |
| 回看实况 | Review the last turn until a new one starts. |
| 轨道上限 | Set the maximum number of animated tracks from 1 to 12. The default is 7. |
| `Ctrl+B` / `Ctrl+K` | Toggle the game sidebar or search games, folders, and recent chats. |

The session menu lets you turn off animation (显示操作动效) or automatic expansion (自动展开分析实况). After a turn, hover over its timing summary for tool and model timings. Token counts depend on what the provider reports.

**Why are there two processes in Task Manager?** One launch starts the desktop interface and a separate worker for model requests, tool calls, and validation. They communicate over a private local pipe. If the worker exits unexpectedly, check the game before continuing. The next action starts a new worker. The app never automatically retries the interrupted request.

## Data and privacy

- Windows Credential Manager stores your API key. The app keeps settings, conversations, modifiers, task progress, logs, and save backups in `data\`. If the app folder is read-only, it uses `%LOCALAPPDATA%\AI万能修改器\data`.
- AI requests send relevant conversation history, task details, and tool results to your chosen provider. The app has no telemetry or automatic log uploads.
- Web search is off by default. If enabled in model settings, queries may be sent to Bing or DuckDuckGo.
- Deleting a game session removes its local chat history. Game files, backups, and modifier definitions remain on disk. Adding the game again creates a new session.

## Run from source

Use Windows x64 and Python 3.12 or 3.13. From the repository root, run the following in PowerShell.

```powershell
uv sync
.\launch.bat
```

You can also use pip.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\launch.bat
```

For startup errors, use `.\launch-debug.bat` or check `data\启动错误.log`.

### Test and build

```powershell
.\.venv\Scripts\python.exe .\run_tests.py
.\.venv\Scripts\python.exe .\tools\实况压力测试.py
.\.venv\Scripts\python.exe -m pip install "pyinstaller>=6.10"
.\.venv\Scripts\python.exe .\build_exe.py
```

Integration tests launch controlled child processes. The optional stress test measures offscreen Qt paint intervals under simulated load. On-screen performance also depends on your hardware and the game. The build produces a self-contained directory at `dist\AI万能修改器\`.

See [Contributing](CONTRIBUTING.md) for the project structure, testing guidelines, and release workflow.

## License

[Apache License 2.0](LICENSE)
