# Discord Mobile Agent Roadmap

## Target Behavior

Discord DM should behave like a remote input/output surface for Codex work, but future implementation must not depend on driving or scraping the interactive tmux TUI:

```text
Discord DM -> bot -> structured Codex worker/interface -> Codex reply -> Discord DM
```

User DM text is considered intentional execution input. Do not require a second confirmation for normal messages from an authorized user.

## Architecture Decision

The tmux bridge is deprecated. It proved useful for validating the mobile workflow, but TUI scraping mixes assistant text with prompt/status/repaint artifacts and is not reliable enough for the long-term design.

Do not build further features on tmux input injection, `capture-pane`, or `pipe-pane` parsing. Future work should use a non-interactive Codex invocation, structured session log, local worker, or API-backed worker. If the current interactive Codex session has no structured control interface, prefer a separate Discord-launched worker over unreliable TUI parsing.

## Execution Order

### 1. Non-Tmux Codex Worker

Status: baseline usable and validated by user DM testing. Ordinary authorized DM messages use `codex exec` with `--json`, `--output-last-message`, stdin prompt input, fixed argv, `shell=False`, per-run artifacts under `var/codex-runs`, a single concurrency lock, and an independent resumable Discord worker session when Codex JSONL exposes a session id or thread id. The durable session pointer is `var/codex-worker-state.json`; deleting that file resets only the Discord worker session and does not touch the interactive Codex TUI session.

Replace the tmux bridge with a worker that accepts Discord DM text, runs Codex work through a stable non-TUI interface, and returns a structured result.

Acceptance:
- Sending a Discord DM creates a worker job without touching the interactive tmux pane.
- Discord receives the worker's final reply.
- Errors are returned explicitly with logs or a run id.
- No reply extraction depends on terminal screen scraping.

### Legacy: Reliable Auto-Submit

Status: implemented locally. The bridge pastes through a named tmux buffer, waits briefly for Codex paste-burst handling to settle, then submits with the configured key.

Find and implement the correct Codex TUI submit sequence for the active tmux pane. Text that appears in Codex must be automatically submitted, not just inserted into the input area.

Acceptance:
- Sending `回复 BRIDGE_OK` in Discord DM causes Codex to execute it.
- Discord receives the reply for that same request.
- If submission fails, the bot reports a clear error.

### 2. Typing / Working State

Status: baseline usable and validated by user DM testing. Successful sends do not emit an intermediate acknowledgement; Discord shows typing while waiting for the final reply, timeout, or error.

When Codex is processing a Discord DM request, Discord should show the bot as typing.

Acceptance:
- Bot shows typing after receiving a DM.
- Typing continues while waiting for Codex output.
- Final reply, timeout, or error is sent back to Discord.

### 3. Structured Reply Capture

Status: baseline usable and validated by user DM testing. Worker v1 uses `codex exec --output-last-message` as the primary reply source. Legacy tmux v2 still exists only for fallback when `codex_worker.enabled` is false; it remains best-effort and is not a stable API.

New reply capture must come from a worker's structured stdout/log/result, not from terminal UI screenshots or tmux pipe streams.

Acceptance:
- Bot returns the new Codex output for the current request.
- Bot does not return historical screen content as if it were a reply.
- Timeout returns an explicit timeout message.
- Bot startup and each bridged DM enable or refresh the configured `pipe-pane` target.

### 4. Startup Automation

Status: implemented as public-repo deployment scripts, a path-rewritten macOS LaunchAgent template, a Linux systemd user-service template, and bilingual README quick-start instructions. `scripts/bootstrap.sh` creates the venv and local config, `scripts/check-deploy.sh` validates the non-secret deployment state, and `scripts/install-service.sh --start` installs/starts the per-user service.

Starting a Codex work session should automatically make the Discord bridge available.

Acceptance:
- A startup script or service ensures the bot is running.
- Fresh clones can bootstrap, validate, and install with documented commands.
- Service templates do not contain maintainer-specific absolute paths.
- Restarting Codex does not require manual bot reconfiguration beyond documented steps.

### 5. Codex Slash Commands

Status: v1 implemented for bot-local bang commands before `!init` and including `!init`. Authorized DM text starting with `!` is intercepted before the ordinary Codex worker and is not sent as a prompt. `//` remains a compatibility alias only for clients that can send it. Implemented commands are `!help`, `!status`, `!worker`, `!cwd`, `!projects`, `!runs`, `!review`, `!diff`, `!new`, `!resume`, `!permissions`, `!mcp`, `!config`, `!model`, `!mode`, `!cancel`, `!profile`, compatibility explanation `!agent`, and `!init`.

Command categories are explicit in code and docs. `!help`, `!status`, `!worker`, `!cwd`, `!runs`, `!diff`, `!mcp`, `!config`, and deprecated `!agent` are read-only text commands. `!agent` does not control Codex TUI `/agent`; it points users to `!profile`. `!diff` and `!review` first check `git rev-parse --is-inside-work-tree` against the active cwd; outside a git repo they return a concise not-git message instead of git usage output. `!diff` reports clean repos as `clean working tree` and suppresses empty successful command output. `!review` is fixed non-interactive review using `codex review --uncommitted`. `!model`, `!mode`, `!profile`, `!projects`, `!resume`, and `!permissions` are state-changing native select commands. `!mode` is a mobile preset over existing state: `safe`/`research` use `read-only` plus `research`, `dev` uses `workspace-write` plus `coding`, and `auto` uses `workspace-write` plus `execution`; it does not enable interactive approvals or danger/full access. `!projects` only lists existing directories from `codex_commands.project_roots`, writes active cwd override state, and clears the worker session id. `!new`, `!init`, and active-job `!cancel` are confirmation/button commands; inactive `!cancel` returns read-only text. Later Codex CLI/TUI slash commands after `!init` are not yet supported.

All native component commands use the shared `OwnedComponentView` contract: owner-only interaction, ephemeral denial for other users, original-message edits, disabled components after final selection, and timeout disable. `!model` runs a two-step select flow for model then reasoning effort. `!mode` stores active mode plus its derived sandbox/profile preset. `!profile` stores the active bot-side worker profile. `!projects` stores the active worker cwd. `!permissions` stores the active safe sandbox and can override the sandbox chosen by a mode preset while leaving the active mode label visible. `!resume` writes `codex-worker-state.json`. `!init` drafts `AGENTS.md` under `var/init-drafts` only; manual local review/apply is required, and Discord never overwrites existing or home-level `AGENTS.md`.

Support sending Codex internal slash commands through Discord without conflicting with Discord slash commands.

Acceptance:
- User can trigger supported bot-local commands through the `!` convention without Discord mobile slash-command interference.
- Unknown `!...` input returns help and is not passed to `codex exec`.
- `!model` can update the non-interactive worker model and reasoning effort without changing token-bearing config; selecting model `default` omits `-m`, and selecting reasoning `default` omits `-c model_reasoning_effort=...`.
- `!mode` can apply mobile worker presets for sandbox/profile without changing model, reasoning, cwd, backend approval policy, or enabling danger/full access.
- `!profile` can update bot-side worker profile through a native select menu without a follow-up text reply.
- `!cwd` shows configured/active cwd and git/session status; `!projects` switches cwd only from configured project roots and resets the worker session id.
- `!agent` returns a deprecation/explanation message and is not presented as Codex TUI `/agent`.
- `!cancel` asks for button confirmation when a worker job is active and returns text when no job is active.
- `!new`, `!resume`, `!permissions`, `!review`, `!diff`, `!mcp`, `!config`, and `!init` are implemented with fixed argv or shared native component flows as appropriate. `!init` is draft-only by default and does not expose an Apply button.
- Future work can map selected `!...` commands to Codex internal slash commands if the non-interactive worker exposes a safe structured path.

### 5a. Pending Bot Interactions

Status: v1 native component framework implemented for `!model`, `!profile`, and active-job `!cancel`. Legacy text pending state is no longer used for current commands. Native component interactions share `OwnedComponentView` for owner checks, ephemeral rejection for other users, original-message edits, and disabled components after selection or timeout.

Acceptance:
- `!profile` returns a native profile select and does not create text pending state.
- Ordinary DM text after `!profile` proceeds to the worker unless it is itself a command.
- Native component commands can use select menus/buttons/modals without falling through to the worker.

### 6. Permission Request Interaction

When Codex asks for permission, Discord should show the request and allow approve/deny from mobile.

Acceptance:
- Discord receives a clear permission request summary.
- User can approve or deny.
- Codex receives the corresponding choice.

## Safety Rules

- Only authorized Discord users may control the bridge.
- Do not expose arbitrary shell execution through Discord.
- Do not inject test input into the real Codex pane unless the user explicitly authorizes the exact test text.
- Use temporary tmux panes/sessions for write experiments.
- Keep token/config out of git; real config lives at `~/.config/discord-mobile-agent/config.json`.
