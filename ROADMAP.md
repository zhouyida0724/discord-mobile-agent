# Discord Mobile Agent Roadmap

## Current Architecture

Discord Mobile Agent is now a non-terminal Discord DM control surface for a
local `codex exec` worker:

```text
Discord DM -> bot command router -> Codex worker -> Discord DM
```

Plain authorized DM text is sent to the worker. Bot-local `!` commands are
handled before the worker and never become Codex prompts.

## Implemented

- Non-interactive worker using fixed `codex exec` argv, `shell=False`, per-run
  artifacts under ignored `var/codex-runs`, and a resumable worker session id
  when Codex JSONL exposes one.
- Discord native component framework for state-changing commands, including
  owner-only interaction, ephemeral rejection for other users, original-message
  edits, timeout disable, and disabled final summaries.
- Public deployment packaging: `scripts/bootstrap.sh`,
  `scripts/check-deploy.sh`, `scripts/install-service.sh`, macOS LaunchAgent
  template, Linux systemd user-service template, and bilingual README.
- Bot-local commands:
  `!help`, `!status`, `!worker`, `!cwd`, `!projects`, `!runs`, `!review`,
  `!diff`, `!new`, `!resume`, `!permissions`, `!mcp`, `!config`, `!model`,
  `!mode`, `!cancel`, `!profile`, compatibility explanation `!agent`, and
  draft-only `!init`.

## Removed

The previous terminal-control fallback has been removed from the product. The
bot no longer pastes into, captures from, or tails an interactive terminal UI.
If `codex_worker.enabled` is false, ordinary DM text returns a clear worker
disabled message instead of using any fallback path.

## Next Work

- Improve `!permissions` only when Codex exposes a stable structured backend
  for permission requests and responses.
- Add richer run inspection for existing `var/codex-runs` artifacts.
- Add packaging polish such as release tags and optional CI.

## Safety Rules

- Keep token/config out of git; real config lives at
  `~/.config/discord-mobile-agent/config.json`.
- Do not expose arbitrary shell execution through Discord.
- Keep `codex_worker.approval_policy` as `never` for this non-interactive
  worker path.
- Keep runtime logs, worker transcripts, generated drafts, and local state under
  ignored `var/`.
