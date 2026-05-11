from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from . import core

LAUNCHAGENT_LABEL = "ai.discord-mobile-agent"
PROFILE_CHOICES = [
    ("research", "Research Agent"),
    ("coding", "Coding Agent"),
    ("testing", "Testing Agent"),
    ("execution", "Execution Agent"),
]
MODE_PRESETS = {
    "safe": {"sandbox": "read-only", "profile": "research"},
    "dev": {"sandbox": "workspace-write", "profile": "coding"},
    "auto": {"sandbox": "workspace-write", "profile": "execution"},
    "research": {"sandbox": "read-only", "profile": "research"},
}
DEFAULT_MODEL = "default"
DEFAULT_REASONING = "default"
DEFAULT_SANDBOX = "workspace-write"
SAFE_SANDBOXES = {"workspace-write", "read-only"}
SECRET_RE = re.compile(r"(?i)\b(token|secret|password|api[_-]?key|authorization)=\S+")


class CommandCategory(str, Enum):
    READ_ONLY = "read-only display"
    STATE_SELECT = "state-changing selection"
    CONFIRMATION = "destructive/confirmation"
    MULTI_STEP_FREEFORM = "multi-step/freeform"


COMMAND_CATEGORIES = {
    "help": CommandCategory.READ_ONLY,
    "status": CommandCategory.READ_ONLY,
    "worker": CommandCategory.READ_ONLY,
    "runs": CommandCategory.READ_ONLY,
    "cwd": CommandCategory.READ_ONLY,
    "review": CommandCategory.READ_ONLY,
    "diff": CommandCategory.READ_ONLY,
    "mcp": CommandCategory.READ_ONLY,
    "config": CommandCategory.READ_ONLY,
    "model": CommandCategory.STATE_SELECT,
    "mode": CommandCategory.STATE_SELECT,
    "profile": CommandCategory.STATE_SELECT,
    "agent": CommandCategory.READ_ONLY,
    "projects": CommandCategory.STATE_SELECT,
    "resume": CommandCategory.STATE_SELECT,
    "permissions": CommandCategory.STATE_SELECT,
    "cancel": CommandCategory.CONFIRMATION,
    "new": CommandCategory.CONFIRMATION,
    "init": CommandCategory.CONFIRMATION,
}


@dataclass(frozen=True)
class ParsedCommand:
    name: str
    args: str
    prefix: str


def command_category(name: str) -> CommandCategory | None:
    return COMMAND_CATEGORIES.get(str(name).strip().lower())


def parse_command(content: str, config: core.CodexCommandsConfig) -> ParsedCommand | None:
    if not config.enabled:
        return None
    stripped = content.strip()
    for prefix in config.prefixes:
        if not stripped.startswith(prefix):
            continue
        remainder = stripped[len(prefix) :].strip()
        if not remainder:
            return ParsedCommand(name="help", args="", prefix=prefix)
        name, _, args = remainder.partition(" ")
        return ParsedCommand(name=name.lower(), args=args.strip(), prefix=prefix)
    return None


def handle_pending_message(
    content: str,
    bot_config: core.BotConfig,
    *,
    user_id: int,
    channel_id: int,
    now: datetime | None = None,
    runner: CwdCommandRunner | None = None,
) -> str | None:
    return None


def handle_command(
    content: str,
    bot_config: core.BotConfig,
    *,
    user_id: int,
    channel_id: int,
    now: datetime | None = None,
    runner: CwdCommandRunner | None = None,
) -> str | None:
    parsed = parse_command(content, bot_config.codex_commands)
    if parsed is None:
        return None

    if parsed.name == "help":
        return _help_text()
    if parsed.name == "status":
        return _status_text(bot_config, user_id=user_id, channel_id=channel_id)
    if parsed.name == "worker":
        return _worker_text(bot_config, user_id=user_id, channel_id=channel_id)
    if parsed.name == "runs":
        return _runs_text(bot_config)
    if parsed.name == "cwd":
        return cwd_text(bot_config, user_id=user_id, channel_id=channel_id, runner=runner)
    if parsed.name == "config":
        return config_text(bot_config, user_id=user_id, channel_id=channel_id)
    if parsed.name == "cancel":
        return "No active worker job to cancel."
    if parsed.name == "profile":
        return "Use the Discord profile selector menu to choose the active worker profile."
    if parsed.name == "agent":
        return "This command does not control Codex TUI /agent. Use !profile for the bot-side worker profile."
    if parsed.name == "model":
        return "Use the Discord model selector menu to choose the active worker model and reasoning."
    if parsed.name == "mode":
        return "Use the Discord mode selector menu to choose a mobile worker mode preset."
    if parsed.name == "new":
        return "Use the Discord confirmation buttons to start a new worker session."
    if parsed.name == "resume":
        return "Use the Discord session selector menu to resume a worker session."
    if parsed.name == "permissions":
        return "Use the Discord permissions selector menu to choose the active sandbox."
    if parsed.name == "projects":
        return "Use the Discord project selector menu to switch the active worker cwd."
    if parsed.name == "init":
        return "Use the Discord confirmation buttons to draft AGENTS.md."

    return f"Unknown command `!{parsed.name}`.\n\n" + _help_text()


def write_active_profile(
    config: core.CodexCommandsConfig,
    *,
    user_id: int,
    channel_id: int,
    profile: str,
    now: datetime | None = None,
) -> None:
    data = _read_json_object(Path(config.profile_state_path))
    key = _interaction_key(user_id, channel_id)
    existing = data.get(key) if isinstance(data.get(key), dict) else {}
    data[key] = {
        **existing,
        "active_profile": profile,
        "updated_at": _now(now).isoformat(),
    }
    _write_json_object(Path(config.profile_state_path), data)


def write_active_model(
    config: core.CodexCommandsConfig,
    *,
    user_id: int,
    channel_id: int,
    model: str,
    now: datetime | None = None,
) -> None:
    existing_reasoning = active_reasoning(config, user_id=user_id, channel_id=channel_id)
    write_active_worker_settings(
        config,
        user_id=user_id,
        channel_id=channel_id,
        model=model,
        reasoning=existing_reasoning,
        now=now,
    )


def write_active_reasoning(
    config: core.CodexCommandsConfig,
    *,
    user_id: int,
    channel_id: int,
    reasoning: str,
    now: datetime | None = None,
) -> None:
    existing_model = active_model(config, user_id=user_id, channel_id=channel_id)
    write_active_worker_settings(
        config,
        user_id=user_id,
        channel_id=channel_id,
        model=existing_model,
        reasoning=reasoning,
        now=now,
    )


def write_active_worker_settings(
    config: core.CodexCommandsConfig,
    *,
    user_id: int,
    channel_id: int,
    model: str,
    reasoning: str,
    now: datetime | None = None,
) -> None:
    normalized_model = str(model).strip() or DEFAULT_MODEL
    normalized_reasoning = str(reasoning).strip() or DEFAULT_REASONING
    data = _read_json_object(Path(config.profile_state_path))
    key = _interaction_key(user_id, channel_id)
    existing = data.get(key) if isinstance(data.get(key), dict) else {}
    data[key] = {
        **existing,
        "active_model": normalized_model,
        "active_reasoning": normalized_reasoning,
        "updated_at": _now(now).isoformat(),
    }
    _write_json_object(Path(config.profile_state_path), data)


def write_active_sandbox(
    config: core.CodexCommandsConfig,
    *,
    user_id: int,
    channel_id: int,
    sandbox: str,
    now: datetime | None = None,
) -> None:
    normalized = str(sandbox).strip() or DEFAULT_SANDBOX
    if normalized not in SAFE_SANDBOXES:
        normalized = DEFAULT_SANDBOX
    data = _read_json_object(Path(config.profile_state_path))
    key = _interaction_key(user_id, channel_id)
    existing = data.get(key) if isinstance(data.get(key), dict) else {}
    data[key] = {
        **existing,
        "active_sandbox": normalized,
        "updated_at": _now(now).isoformat(),
    }
    _write_json_object(Path(config.profile_state_path), data)


def write_active_mode(
    config: core.CodexCommandsConfig,
    *,
    user_id: int,
    channel_id: int,
    mode: str,
    now: datetime | None = None,
) -> None:
    normalized = str(mode).strip().lower()
    if normalized not in MODE_PRESETS:
        raise ValueError(f"unknown mode preset: {mode}")
    preset = MODE_PRESETS[normalized]
    data = _read_json_object(Path(config.profile_state_path))
    key = _interaction_key(user_id, channel_id)
    existing = data.get(key) if isinstance(data.get(key), dict) else {}
    data[key] = {
        **existing,
        "active_mode": normalized,
        "active_sandbox": preset["sandbox"],
        "active_profile": preset["profile"],
        "updated_at": _now(now).isoformat(),
    }
    _write_json_object(Path(config.profile_state_path), data)


def write_active_cwd(
    bot_config: core.BotConfig,
    *,
    user_id: int,
    channel_id: int,
    cwd: str,
    now: datetime | None = None,
) -> None:
    selected = _resolve_path(cwd)
    valid = {_resolve_path(path) for path in valid_project_roots(bot_config)}
    if selected not in valid:
        raise ValueError(f"cwd is not in configured project_roots: {cwd}")
    data = _read_json_object(Path(bot_config.codex_commands.profile_state_path))
    key = _interaction_key(user_id, channel_id)
    existing = data.get(key) if isinstance(data.get(key), dict) else {}
    data[key] = {
        **existing,
        "active_cwd": selected,
        "updated_at": _now(now).isoformat(),
    }
    _write_json_object(Path(bot_config.codex_commands.profile_state_path), data)


def active_profile(config: core.CodexCommandsConfig, *, user_id: int, channel_id: int) -> str:
    data = _read_json_object(Path(config.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict):
        return "default"
    profile = str(item.get("active_profile", "")).strip()
    return profile or "default"


def active_mode(config: core.CodexCommandsConfig, *, user_id: int, channel_id: int) -> str:
    data = _read_json_object(Path(config.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict):
        return "default"
    mode = str(item.get("active_mode", "")).strip().lower()
    return mode if mode in MODE_PRESETS else "default"


def active_model(config: core.CodexCommandsConfig, *, user_id: int, channel_id: int) -> str:
    data = _read_json_object(Path(config.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict):
        return DEFAULT_MODEL
    model = str(item.get("active_model", "")).strip()
    return model or DEFAULT_MODEL


def active_reasoning(config: core.CodexCommandsConfig, *, user_id: int, channel_id: int) -> str:
    data = _read_json_object(Path(config.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict):
        return DEFAULT_REASONING
    reasoning = str(item.get("active_reasoning", "")).strip()
    return reasoning or DEFAULT_REASONING


def active_sandbox(config: core.CodexCommandsConfig, *, user_id: int, channel_id: int) -> str:
    data = _read_json_object(Path(config.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict):
        return DEFAULT_SANDBOX
    sandbox = str(item.get("active_sandbox", "")).strip()
    if sandbox not in SAFE_SANDBOXES:
        return DEFAULT_SANDBOX
    return sandbox


def active_cwd(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    data = _read_json_object(Path(bot_config.codex_commands.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if isinstance(item, dict):
        selected = str(item.get("active_cwd", "")).strip()
        valid = {_resolve_path(path) for path in valid_project_roots(bot_config)}
        if selected and _resolve_path(selected) in valid:
            return _resolve_path(selected)
    return _resolve_path(bot_config.codex_worker.cwd)


def worker_cwd_override(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    return active_cwd(bot_config, user_id=user_id, channel_id=channel_id)


def worker_model_override(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str | None:
    data = _read_json_object(Path(bot_config.codex_commands.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict) or "active_model" not in item:
        return None
    model = str(item.get("active_model", "")).strip() or DEFAULT_MODEL
    if model == DEFAULT_MODEL:
        return ""
    return model


def worker_reasoning_override(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str | None:
    data = _read_json_object(Path(bot_config.codex_commands.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict) or "active_reasoning" not in item:
        return None
    reasoning = str(item.get("active_reasoning", "")).strip() or DEFAULT_REASONING
    if reasoning == DEFAULT_REASONING:
        return ""
    return reasoning


def worker_sandbox_override(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str | None:
    data = _read_json_object(Path(bot_config.codex_commands.profile_state_path))
    item = data.get(_interaction_key(user_id, channel_id))
    if not isinstance(item, dict) or "active_sandbox" not in item:
        return None
    sandbox = str(item.get("active_sandbox", "")).strip()
    if sandbox not in SAFE_SANDBOXES:
        return None
    return sandbox


def active_model_label(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    override = worker_model_override(bot_config, user_id=user_id, channel_id=channel_id)
    if override is None:
        return bot_config.codex_worker.model or DEFAULT_MODEL
    return override or DEFAULT_MODEL


def active_reasoning_label(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    override = worker_reasoning_override(bot_config, user_id=user_id, channel_id=channel_id)
    return override or DEFAULT_REASONING


def active_sandbox_label(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    override = worker_sandbox_override(bot_config, user_id=user_id, channel_id=channel_id)
    return override or bot_config.codex_worker.sandbox


def configured_project_roots(bot_config: core.BotConfig) -> list[str]:
    roots = bot_config.codex_commands.project_roots or [bot_config.codex_worker.cwd]
    return [_resolve_path(root) for root in roots if str(root).strip()]


def valid_project_roots(bot_config: core.BotConfig) -> list[str]:
    valid: list[str] = []
    seen: set[str] = set()
    for root in configured_project_roots(bot_config):
        if root in seen:
            continue
        seen.add(root)
        if Path(root).is_dir():
            valid.append(root)
    return valid


CommandRunner = Callable[[list[str]], core.CommandResult]
CwdCommandRunner = Callable[..., core.CommandResult]


def config_text(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    worker = bot_config.codex_worker
    state_path = Path(worker.run_dir).parent / "codex-worker-state.json"
    cwd = active_cwd(bot_config, user_id=user_id, channel_id=channel_id)
    return core.truncate_for_discord(
        "\n".join(
            [
                "Non-sensitive config:",
                f"commands_enabled: {str(bot_config.codex_commands.enabled).lower()}",
                f"prefixes: {', '.join(bot_config.codex_commands.prefixes)}",
                f"worker_enabled: {str(worker.enabled).lower()}",
                f"configured_cwd: {worker.cwd}",
                f"active_cwd: {cwd}",
                f"project_roots: {', '.join(configured_project_roots(bot_config))}",
                f"configured_model: {worker.model or '(default)'}",
                f"active_model: {active_model_label(bot_config, user_id=user_id, channel_id=channel_id)}",
                f"active_reasoning: {active_reasoning_label(bot_config, user_id=user_id, channel_id=channel_id)}",
                f"active_mode: {active_mode(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)}",
                f"active_sandbox: {active_sandbox_label(bot_config, user_id=user_id, channel_id=channel_id)}",
                f"active_profile: {active_profile(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)}",
                f"resume_session: {str(worker.resume_session).lower()}",
                f"run_dir: {worker.run_dir}",
                f"state_path: {state_path}",
                f"launchagent_label: {LAUNCHAGENT_LABEL}",
            ]
        )
    )


def cwd_text(
    bot_config: core.BotConfig,
    *,
    user_id: int,
    channel_id: int,
    runner: CwdCommandRunner | None = None,
) -> str:
    cwd = active_cwd(bot_config, user_id=user_id, channel_id=channel_id)
    exists = Path(cwd).is_dir()
    state_path = Path(bot_config.codex_worker.run_dir).parent / "codex-worker-state.json"
    session_id = _read_session_id(state_path)
    git_repo = False
    if exists:
        run = runner or _run_fixed_cwd_command
        result = run(["git", "rev-parse", "--is-inside-work-tree"], cwd=cwd, timeout_seconds=5)
        git_repo = result.ok and result.stdout.strip().lower() == "true"
    return core.truncate_for_discord(
        "\n".join(
            [
                "Worker cwd:",
                f"configured_cwd: {bot_config.codex_worker.cwd}",
                f"active_cwd: {cwd}",
                f"active_cwd_exists: {str(exists).lower()}",
                f"active_cwd_git_repo: {str(git_repo).lower()}",
                f"session_id: {session_id or '(none)'}",
            ]
        )
    )


def diff_text(
    bot_config: core.BotConfig,
    *,
    user_id: int | None = None,
    channel_id: int | None = None,
    runner: CwdCommandRunner | None = None,
) -> str:
    run = runner or _run_fixed_cwd_command
    cwd = _effective_cwd(bot_config, user_id=user_id, channel_id=channel_id)
    not_git = _not_git_repo_message(bot_config, cwd=cwd, runner=run)
    if not_git is not None:
        return not_git
    parts = [f"Git status for {cwd}:"]
    for argv, title in (
        (["git", "status", "--short"], "status"),
        (["git", "diff", "--stat"], "diff stat"),
        (["git", "diff", "--"], "diff"),
    ):
        result = run(argv, cwd=cwd, timeout_seconds=10)
        rendered = _render_git_diff_result(result)
        if not rendered:
            continue
        label = f"{title} error" if not result.ok else title
        parts.append(f"\n[{label}]")
        parts.append(rendered)
    if len(parts) == 1:
        return f"Git status for {cwd}: clean working tree."
    return core.truncate_for_discord("\n".join(parts), limit=3500)


def review_text(
    bot_config: core.BotConfig,
    *,
    user_id: int | None = None,
    channel_id: int | None = None,
    runner: CwdCommandRunner | None = None,
) -> str:
    run = runner or _run_fixed_cwd_command
    cwd = _effective_cwd(bot_config, user_id=user_id, channel_id=channel_id)
    not_git = _not_git_repo_message(bot_config, cwd=cwd, runner=run)
    if not_git is not None:
        return not_git
    result = run(
        [bot_config.codex_worker.codex_path, "review", "--uncommitted"],
        cwd=cwd,
        timeout_seconds=bot_config.codex_worker.timeout_seconds,
    )
    return core.truncate_for_discord("Codex review:\n" + _redact(result.output_text()), limit=3500)


def mcp_text(
    bot_config: core.BotConfig,
    *,
    user_id: int | None = None,
    channel_id: int | None = None,
    runner: CwdCommandRunner | None = None,
) -> str:
    run = runner or _run_fixed_cwd_command
    result = run(
        [bot_config.codex_worker.codex_path, "mcp", "list"],
        cwd=_effective_cwd(bot_config, user_id=user_id, channel_id=channel_id),
        timeout_seconds=10,
    )
    return core.truncate_for_discord("MCP servers:\n" + _redact(result.output_text()), limit=3500)


def _not_git_repo_message(bot_config: core.BotConfig, *, cwd: str, runner: CwdCommandRunner) -> str | None:
    result = runner(["git", "rev-parse", "--is-inside-work-tree"], cwd=cwd, timeout_seconds=5)
    if result.ok and result.stdout.strip().lower() == "true":
        return None
    return f"Not a git repository: {cwd}. Set codex_worker.cwd to a project directory or use !config to inspect cwd."


def _effective_cwd(bot_config: core.BotConfig, *, user_id: int | None, channel_id: int | None) -> str:
    if user_id is None or channel_id is None:
        return _resolve_path(bot_config.codex_worker.cwd)
    return active_cwd(bot_config, user_id=user_id, channel_id=channel_id)


def _render_git_diff_result(result: core.CommandResult) -> str:
    stdout = _redact(result.stdout.strip())
    stderr = _redact(result.stderr.strip())
    if result.ok:
        return stdout
    if result.timed_out:
        return f"{result.argv[0]} timed out"
    return f"{' '.join(result.argv[:2])} failed with code {result.returncode}"


def resume_session_candidates(bot_config: core.BotConfig) -> list[str]:
    seen: list[str] = []
    state_path = Path(bot_config.codex_worker.run_dir).parent / "codex-worker-state.json"
    _append_unique(seen, _read_session_id(state_path))
    run_dir = Path(bot_config.codex_worker.run_dir)
    if run_dir.exists():
        for path in sorted((p for p in run_dir.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
            status = _read_json_object(path / "status.json")
            _append_unique(seen, str(status.get("session_id", "")).strip())
            _append_unique(seen, _session_id_from_jsonl(path / "stdout.jsonl"))
            if len(seen) >= 25:
                break
    return seen[:25]


def write_worker_session(bot_config: core.BotConfig, session_id: str) -> None:
    state_path = Path(bot_config.codex_worker.run_dir).parent / "codex-worker-state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"session_id": session_id, "updated_at": _now().isoformat()}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def reset_worker_session(bot_config: core.BotConfig) -> bool:
    state_path = Path(bot_config.codex_worker.run_dir).parent / "codex-worker-state.json"
    if state_path.exists():
        state_path.unlink()
        return True
    return False


def generate_init_draft(bot_config: core.BotConfig, *, runner: CwdCommandRunner | None = None) -> Path:
    draft_dir = Path(bot_config.codex_worker.run_dir).parent / "init-drafts" / uuid.uuid4().hex[:12]
    draft_dir.mkdir(parents=True, exist_ok=False)
    draft_path = draft_dir / "AGENTS.md"
    prompt = (
        "Draft an AGENTS.md contributor and coding-agent guidance file for this repository. "
        "Return only the complete Markdown content for AGENTS.md. Do not modify files."
    )
    result = _run_codex_draft(bot_config, draft_path=draft_path, prompt=prompt, runner=runner)
    draft_text = draft_path.read_text(encoding="utf-8", errors="replace") if draft_path.exists() else ""
    if not draft_text.strip():
        draft_text = result.output_text()
    draft_path.write_text(_redact(draft_text).strip() or "# Agent Guidelines\n", encoding="utf-8")
    return draft_path


def _help_text() -> str:
    return "\n".join(
        [
            "Available DM commands:",
            "!help - show this help",
            "!status - show bot, LaunchAgent, and worker status",
            "!worker - show non-sensitive worker configuration and state",
            "!cwd - show active worker cwd and git/session status",
            "!projects - switch active worker cwd from configured project roots",
            "!runs - list the latest 5 Codex worker runs",
            "!review - run codex review --uncommitted",
            "!diff - show git status and diff summary",
            "!new - confirm starting a new Discord worker session",
            "!resume - resume a previous Discord worker session",
            "!permissions - choose worker sandbox permissions",
            "!mcp - list MCP servers without secrets",
            "!config - show non-sensitive bot and worker config",
            "!model - choose the active Codex worker model and reasoning",
            "!mode - choose mobile worker mode preset",
            "!cancel - confirm cancellation for an active worker job",
            "!profile - choose a bot-side worker profile with a native select menu",
            "!init - draft AGENTS.md only; manual local review/apply required",
            "",
            "Deprecated: !agent only explains that Codex TUI /agent is not controlled here; use !profile.",
            "",
            "`//...` remains a compatibility alias when Discord lets it through.",
            "Single-slash Discord commands are separate; ordinary DM text still goes to Codex worker.",
        ]
    )


def _status_text(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    hostname = platform.node() or "unknown-host"
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    launchagent = _launchagent_status()
    profile = active_profile(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)
    mode = active_mode(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)
    model = active_model_label(bot_config, user_id=user_id, channel_id=channel_id)
    reasoning = active_reasoning_label(bot_config, user_id=user_id, channel_id=channel_id)
    sandbox = active_sandbox_label(bot_config, user_id=user_id, channel_id=channel_id)
    cwd = active_cwd(bot_config, user_id=user_id, channel_id=channel_id)
    return core.truncate_for_discord(
        "\n".join(
            [
                f"host: {hostname}",
                f"time: {now}",
                "bot: command_router=enabled",
                f"launchagent: {launchagent}",
                f"worker: enabled={str(bot_config.codex_worker.enabled).lower()} active_cwd={cwd} active_mode={mode} active_profile={profile} active_model={model} active_reasoning={reasoning} active_sandbox={sandbox}",
            ]
        )
    )


def _worker_text(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    worker = bot_config.codex_worker
    state_path = Path(worker.run_dir).parent / "codex-worker-state.json"
    session_id = _read_session_id(state_path)
    profile = active_profile(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)
    mode = active_mode(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)
    model = active_model_label(bot_config, user_id=user_id, channel_id=channel_id)
    reasoning = active_reasoning_label(bot_config, user_id=user_id, channel_id=channel_id)
    sandbox = active_sandbox_label(bot_config, user_id=user_id, channel_id=channel_id)
    cwd = active_cwd(bot_config, user_id=user_id, channel_id=channel_id)
    return core.truncate_for_discord(
        "\n".join(
            [
                f"enabled: {str(worker.enabled).lower()}",
                f"configured_cwd: {worker.cwd}",
                f"active_cwd: {cwd}",
                f"configured_model: {worker.model or '(default)'}",
                f"active_model: {model}",
                f"active_reasoning: {reasoning}",
                f"active_mode: {mode}",
                f"active_sandbox: {sandbox}",
                f"resume_session: {str(worker.resume_session).lower()}",
                f"state_path: {state_path}",
                f"state_exists: {str(state_path.exists()).lower()}",
                f"session_id: {session_id or '(none)'}",
                f"active_profile: {profile}",
            ]
        )
    )


def _runs_text(bot_config: core.BotConfig) -> str:
    run_dir = Path(bot_config.codex_worker.run_dir)
    if not run_dir.exists():
        return f"No runs found. run_dir={run_dir}"

    entries = []
    for path in run_dir.iterdir():
        if not path.is_dir():
            continue
        status_path = path / "status.json"
        status_data = _read_json_object(status_path)
        status = str(status_data.get("status", "unknown"))
        run_id = str(status_data.get("run_id", path.name))
        mtime = status_path.stat().st_mtime if status_path.exists() else path.stat().st_mtime
        entries.append((mtime, run_id, status))

    if not entries:
        return f"No runs found. run_dir={run_dir}"

    lines = ["Latest Codex worker runs:"]
    for mtime, run_id, status in sorted(entries, key=lambda item: (item[0], item[1]), reverse=True)[:5]:
        mtime_text = datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds")
        lines.append(f"{run_id} {status} mtime={mtime_text}")
    return core.truncate_for_discord("\n".join(lines))


def _launchagent_status() -> str:
    label = f"gui/{os.getuid()}/{LAUNCHAGENT_LABEL}"
    result = core.run_fixed_command_result(["launchctl", "print", label], timeout_seconds=3)
    if result.ok:
        return f"loaded label={LAUNCHAGENT_LABEL}"
    return f"not-loaded label={LAUNCHAGENT_LABEL}"


def _read_session_id(path: Path) -> str:
    data = _read_json_object(path)
    return str(data.get("session_id", "")).strip()


def _session_id_from_jsonl(path: Path) -> str:
    if not path.exists():
        return ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        found = _find_session_id(event)
        if found:
            return found
    return ""


def _find_session_id(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("session_id", "sessionId", "thread_id", "threadId"):
            raw = value.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
        payload = value.get("payload")
        if isinstance(payload, dict):
            found = _find_session_id(payload)
            if found:
                return found
        for nested in value.values():
            found = _find_session_id(nested)
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = _find_session_id(item)
            if found:
                return found
    return ""


def _append_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def _run_fixed_cwd_command(argv: list[str], *, cwd: str, timeout_seconds: int) -> core.CommandResult:
    try:
        completed = subprocess.run(
            argv,
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            shell=False,
        )
    except FileNotFoundError:
        return core.CommandResult(argv=argv, returncode=127, stderr=f"{argv[0]} not found")
    except subprocess.TimeoutExpired:
        return core.CommandResult(argv=argv, returncode=None, stderr=f"{argv[0]} timed out", timed_out=True)
    return core.CommandResult(argv=argv, returncode=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)


def _run_codex_draft(
    bot_config: core.BotConfig,
    *,
    draft_path: Path,
    prompt: str,
    runner: CwdCommandRunner | None,
) -> core.CommandResult:
    argv = [
        bot_config.codex_worker.codex_path,
        "exec",
        "--json",
        "--output-last-message",
        str(draft_path),
        "-C",
        bot_config.codex_worker.cwd,
        "-s",
        bot_config.codex_worker.sandbox,
        "--skip-git-repo-check",
        "-c",
        'approval_policy="never"',
        "-",
    ]
    if runner is not None:
        return runner(argv, cwd=bot_config.codex_worker.cwd, timeout_seconds=bot_config.codex_worker.timeout_seconds)
    try:
        completed = subprocess.run(
            argv,
            cwd=bot_config.codex_worker.cwd,
            input=prompt,
            text=True,
            check=False,
            capture_output=True,
            timeout=bot_config.codex_worker.timeout_seconds,
            shell=False,
        )
    except FileNotFoundError:
        return core.CommandResult(argv=argv, returncode=127, stderr=f"{argv[0]} not found")
    except subprocess.TimeoutExpired:
        return core.CommandResult(argv=argv, returncode=None, stderr=f"{argv[0]} timed out", timed_out=True)
    return core.CommandResult(argv=argv, returncode=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)


def _redact(text: str) -> str:
    return SECRET_RE.sub(lambda match: f"{match.group(1)}=[redacted]", text)


def _interaction_key(user_id: int, channel_id: int) -> str:
    return f"{int(user_id)}:{int(channel_id)}"


def _resolve_path(path: str) -> str:
    return str(Path(str(path)).expanduser().absolute())


def _now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _read_json_object(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def _write_json_object(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
