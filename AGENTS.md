# RFBuffer

## Scope

Build the background Speed buffer and Windows settings application specified in README.md. The user expanded scope to any selected caster name on verified Cerberus clients. Keep the original sibling `../rfoverlay` application intact. Respond to the user in Russian.

User requirements: Espada/Espadaa only; incoming whispers and white/local chat; case-insensitive substring matching for вв, ускорение, velo, velocity, speed, dd, мудщ (the last two cover the wrong keyboard layout); configurable hotbar row 1–5 / slot 1–10 (defaults 1/5); never take focus or control away from oligarh.

Both repeat_interval and cast_interval are 1 second, as explicitly requested. Since 1.1.2, skip already-active Speed only when verified in the recipient's own local client (target_client); bind its PID/avatar/name/actor ID and map and revalidate read-only in the DLL. A readable partial jastip_view must not veto a fresh request: it retains stale positives after death/respawn and can miss other effects. It may refresh an already-active remote buff, a documented tradeoff. Unreadable effect state still blocks attempts. Never replace live effect reads with a guessed buff-duration timer.

Since 1.1.1 a normal completed invoked_unconfirmed call retains its request until Speed is observed, with at most three invocations within the original TTL and the configured intervals. Rotate attempted/deferred requests behind other recipients. Never retry transport-uncertain/faulted calls; these still disable the executor. Observed effects are not server attribution of our cast. SpeechCursor discounts only measured synchronous action time from its polling-gap guard; identity changes/errors still rebaseline. Do not regress to consuming every invocation immediately.

For partial foreign effects, completion requires absence→presence or a changed application stamp compared with preflight, bound to the same actor pointer/ID/source. An unchanged pre-existing positive is not completion. Stamps come from applied + 0x0C; two AddSFItem code fingerprints validate their layout. Compare stamps only for equality/change, never derive an expiry timer from them.

Since 1.1.3, prioritize pending recipients with fewer service turns so first attempts precede retries; preserve FIFO within each round. SnapshotChanged is only a known torn snapshot (world/map/panel changes during read): keep attachment/queue, pause actions, retry at poll_interval. A successful new identity resets old requests; real read/access/identity failures still detach and reset. Do not turn arbitrary exceptions into transient ones or extend request TTL on retry/spam.

## Current implementation

Production desktop: `rfbuffer/desktop.py`, `tools/desktop_entry.py`, `RFBuffer.spec`, `tools/build_windows.py`. Frozen EXE defaults to settings UI; `--worker` routes to the existing CLI without loading Qt. Desktop settings/runtime live in `%LOCALAPPDATA%/RFBuffer`, with separate hashed directories per character. Repository diagnostics stay under ignored `out/`. Fresh packages contain no selected character or personal runtime. Closing the window stops its own worker gracefully; minimize keeps it running. Identify worker status by run_id, fresh updated_at, actual process and selected name, never an old status file alone.

Any configured caster is allowed; Source verifies the live name each read, and IPC v5 (140 bytes, magic 0x52464135) binds actual casterName, avatar, avatarId and 1-based hotbarRow/hotbarSlot for native revalidation. Python/native protocol must be rebuilt together. Keep guild filters and existing effect checks. The configured row must be selected in-game; never switch the game panel or synthesize keys. Reader and native module both validate row/slot bounds and both representations of the selected binding. GUI lifecycle smoke test: `tools/check_desktop.py` uses an absent test name and never casts. The generic caster path has unit coverage; do not claim live casts on arbitrary names were verified.

Read README.md and knowledge/progress.md before continuing. Default mode is monitor-only; `--cast` / `launch_buffer.cmd` enables the background buffer. Do not describe an attempted key press, diagnostic callback or queued request as a successful cast. Runtime results remain `invoked_unconfirmed`; a specific trial on oligarh was confirmed by the user.

Live process IDs, HWNDs and actor pointers expire. Discover windows and verify the actual character every time. Retain executable SHA-256 and code-fingerprint checks; do not infer layout compatibility from the filename. The Python reader requires only QUERY_LIMITED_INFORMATION and VM_READ.

On 2026-11-30 the user approved the ping-only diagnostic and then explicitly authorized gameplay trials: «да, все попытки разрешаю». Do not ask again for these attempts. Ping callbacks passed with JASTIP active and with verified oligarh active. The separate action DLL invoked Speed on oligarh in the background, and the user confirmed the buff appeared/refreshed. Keep the ping-only DLL separate from gameplay code. User confirmation of this trial is not automatic server confirmation of every future cast.

Windows packages are under `C:/Users/Oleksandr/Downloads/RFBuffer-<version>/RFBuffer/RFBuffer.exe`; revalidate the running version, selected character and live state each time. `out/status.json` is the old source-run status; use LocalAppData workers status for the GUI. `out/production-session.json` records its path, not a permanent PID. ZIP in the release parent directory contains fresh settings; the current user's settings are separate in LocalAppData.

Desktop 1.0.1 uses `desktop_widgets.py`: frameless shell, custom titlebar, native user-initiated move/resize, styled character popup, and explicit +/- steppers. Pause step is 0.1 s (minimum 1 s); TTL step is 1 s. Number input accepts dot/comma, holds repeat, limits disable buttons, wheel changes are ignored. Configuration stays locked while the worker runs, with a visible explanation. `tools/check_controls.py` exercises hidden Qt controls without starting a worker; `tools/check_desktop.py` covers the worker lifecycle. Keep the graceful close path and WA_ShowWithoutActivating when changing window chrome.

## Validation

Use Python 3.12+ for unit tests: `python -m unittest discover -s tests -v`. Use Windows Python for Win32 interaction. `tools/check_probe.py` tests only our disposable helper process. Do not replace it with a live game test silently.

Do not log full chats or retain broad process-memory dumps in the repository. Runtime artifacts belong under ignored `out/`. Keep observed facts, hypotheses and unfinished work distinct in knowledge files.

## Public repository and automated releases

Origin is https://github.com/sashkaoligarh/rf-buffer; default branch main. The user requested publishing the README and Windows build/release automation. `.github/workflows/windows-release.yml` builds on Windows Server 2022 and publishes only main pushes/manual runs after unit, disposable-helper, GUI and frozen-EXE tests. PRs build without release permissions. Never add live-game tests to CI. Build-tool constraints are in requirements-build.txt; official actions are pinned by commit SHA.

Project version comes from pyproject.toml only. `tools/build_windows.py --build-id RUN_NUMBER.RUN_ATTEMPT --github-output PATH` creates unique CI versions/tags and emits job outputs after successful packaging. A separate release job checks SHA-256, uploads draft assets, then publishes Latest. No manual PAT is required by the workflow. The user explicitly wants README.md exclusively for downloads, installation, settings and usage, with no development/build/CI sections or developer-guide links. Developer details may stay separately in docs/DEVELOPMENT.md; the screenshot in docs/assets/settings.png is a fresh, empty UI without personal runtime data.

Legacy settings may contain `hotkey`; load through Settings.from_mapping, which drops only that unused old label and preserves/defaults hotbar_row/hotbar_slot. New settings do not store a key label. Source accepts character,row,slot; HotbarSlot carries the requested binding independently of selected_row; Action.prepare binds that position into IPC v5. Changing a position is a stopped-GUI operation and does not switch any game panel.
