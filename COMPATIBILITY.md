# Compatibility and test results

**English** · [简体中文](COMPATIBILITY.zh-CN.md)

The results below apply to the listed game versions and fields. A change can read back correctly while the game continues to use a different value. Check the visible result and a gameplay action such as a purchase.

## Recorded results

| Game and build | Field | Result | Restart evidence |
| --- | --- | --- | --- |
| Controlled Python test process | Integer and double values | A purchase went from insufficient funds to success and deducted the correct amount. | Two independent launches passed. |
| *Balatro* on Steam, executable SHA-256 `0d75fe16…de93f47` | Gold | A player reported success. The adapter still needs formal verification. | Incomplete. The byte pattern was ambiguous after restart. |
| *Meme Mayhem* 0.24.47 on Steam, asset SHA-256 `d2c5f36b…cfb1050` | Starting gold in a standard run | Started with 10,000 and reached 10,025 after the first fight. Restoring a test copy reproduced the original SHA-256. | After relaunch, a 45-gold purchase reduced the balance from 10,100 to 10,055 and increased energy recovery from 10 to 50. |
| *Meme Mayhem* 0.24.47 on Steam, x64 | In-run gold via the [official Lua mod API](https://github.com/MemeMayhem/ModExamples/wiki/Api-List#utility) | Gold rose from 0 to 10,000, then reached 10,050 after two fights. | The installed mod loaded on restart. |
| Other single-player games without a dedicated adapter | Varies | No general success rate available. | Unverified. |

## Coverage by method

- **Memory rules** — Module offsets and unique byte patterns passed controlled-process tests. Pointer chains still require real-game validation. A fixed address expires with the game process.
- **Game-specific adapters** — The LÖVE/Lua adapter can resolve game data again for each run. The two independent restart checks for *Balatro* remain outstanding.
- **Save files and configuration** — Tests cover field discovery, previews, backups, and atomic updates of supported plain-text formats. Real-game validation is pending.
- **SQLite** — Tests cover inspection, database backups, row updates, and readback. Binary BLOB saves are unsupported. Real-game validation is pending.
- **Asset bundles and official mods** — See the two separate *Meme Mayhem* cases above. Results for starting gold and an active run describe different changes.

## Known failures and limits

In *Balatro*, repeatedly regenerating a byte pattern for gold failed after restart. The app declined to apply an ambiguous match. In *Meme Mayhem*, two memory searches each found a single writable value, yet neither affected the displayed or spendable balance.

The app applies one field at a time. Switching modifiers releases any active lock. Locks update every half second and cannot reliably hold values recalculated every frame. Game restarts invalidate unfinished memory searches. Encrypted and binary saves need dedicated adapters. Server-controlled values are unsupported.

## Recording a verified result

For a reusable memory modifier, record the following evidence before marking a game and version fully verified in this table.

1. Apply the change in the target build and confirm its effect in actual gameplay.
2. On two independent game launches, check the result against the value currently shown on screen.
3. On a third fresh launch, demonstrate that the saved rule works offline without a model call.
4. Retain the local logs in `data/日志/写入审计.jsonl` and `data/日志/工具调用.jsonl`. Share only sanitized findings.

Include the build, field, and number of successes out of the total attempts. The extra offline demonstration documents game compatibility beyond the two checks used for the in-app status.
