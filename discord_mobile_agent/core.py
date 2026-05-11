from __future__ import annotations

import json
import platform
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

DISCORD_MESSAGE_LIMIT = 1900
DEFAULT_CODEX_COMMAND_PREFIXES = ["!", "//"]
DEFAULT_CODEX_MODEL_OPTIONS = ["default", "gpt-5.5", "gpt-5.4", "gpt-5.4-mini"]
DEFAULT_CODEX_REASONING_OPTIONS = ["default", "low", "medium", "high", "xhigh"]


class ConfigError(Exception):
    """Raised when local bot config is missing or unsafe."""


@dataclass(frozen=True)
class LogTarget:
    name: str
    path: str


@dataclass(frozen=True)
class CodexWorkerConfig:
    enabled: bool = False
    codex_path: str = "codex"
    cwd: str = str(Path.home())
    model: str = ""
    sandbox: str = "workspace-write"
    approval_policy: str = "never"
    timeout_seconds: int = 300
    run_dir: str = field(
        default_factory=lambda: str(Path(__file__).resolve().parents[1] / "var" / "codex-runs")
    )
    resume_session: bool = True
    max_concurrent_jobs: int = 1


@dataclass(frozen=True)
class CodexCommandsConfig:
    enabled: bool = True
    prefixes: list[str] = field(default_factory=lambda: list(DEFAULT_CODEX_COMMAND_PREFIXES))
    pending_timeout_seconds: int = 300
    model_options: list[str] = field(default_factory=lambda: list(DEFAULT_CODEX_MODEL_OPTIONS))
    reasoning_options: list[str] = field(default_factory=lambda: list(DEFAULT_CODEX_REASONING_OPTIONS))
    project_roots: list[str] = field(default_factory=list)
    interaction_state_path: str = field(
        default_factory=lambda: str(default_var_dir() / "interactions" / "pending_interactions.json")
    )
    profile_state_path: str = field(
        default_factory=lambda: str(default_var_dir() / "interactions" / "worker_profile.json")
    )


@dataclass(frozen=True)
class CommandResult:
    argv: list[str]
    returncode: int | None
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def output_text(self) -> str:
        output = "\n".join(part for part in (self.stdout.strip(), self.stderr.strip()) if part)
        if output:
            return output
        if self.timed_out:
            return f"{self.argv[0]} timed out"
        return f"{self.argv[0]} exited with code {self.returncode}"


@dataclass(frozen=True)
class BotConfig:
    discord_token: str
    guild_id: int | None = None
    proxy_url: str | None = None
    allowed_user_ids: list[int] = field(default_factory=list)
    allowed_channel_ids: list[int] = field(default_factory=list)
    log_targets: list[LogTarget] = field(default_factory=list)
    codex_worker: CodexWorkerConfig = field(default_factory=CodexWorkerConfig)
    codex_commands: CodexCommandsConfig = field(default_factory=CodexCommandsConfig)


def default_config_path() -> Path:
    return Path.home() / ".config" / "discord-mobile-agent" / "config.json"


def package_root() -> Path:
    return Path(__file__).resolve().parents[1]


def default_var_dir() -> Path:
    return package_root() / "var"


def load_config(path: Path | None = None) -> BotConfig:
    config_path = path or default_config_path()
    if not config_path.exists():
        raise ConfigError(f"Missing config file: {config_path}")

    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {config_path}: {exc}") from exc

    token = str(raw.get("discord_token", "")).strip()
    if not token or token.startswith("PASTE_"):
        raise ConfigError("discord_token must be set in the local config file")

    allowed_user_ids = _int_list(raw.get("allowed_user_ids", []), "allowed_user_ids")
    allowed_channel_ids = _int_list(raw.get("allowed_channel_ids", []), "allowed_channel_ids")
    if not allowed_user_ids:
        raise ConfigError("allowed_user_ids must be non-empty; empty user allow lists deny all requests")

    guild_id = raw.get("guild_id")
    parsed_guild_id = int(guild_id) if guild_id not in (None, "") else None
    log_targets = [
        LogTarget(name=str(item["name"]), path=str(item["path"]))
        for item in raw.get("log_targets", [])
        if isinstance(item, dict) and "name" in item and "path" in item
    ]
    codex_worker = _codex_worker_config(raw.get("codex_worker", {}))
    codex_commands = _codex_commands_config(raw.get("codex_commands", {}), fallback_project_root=codex_worker.cwd)

    return BotConfig(
        discord_token=token,
        guild_id=parsed_guild_id,
        proxy_url=str(raw.get("proxy_url", "")).strip() or None,
        allowed_user_ids=allowed_user_ids,
        allowed_channel_ids=allowed_channel_ids,
        log_targets=log_targets,
        codex_worker=codex_worker,
        codex_commands=codex_commands,
    )


def _int_list(value: Any, field_name: str) -> list[int]:
    if not isinstance(value, list):
        raise ConfigError(f"{field_name} must be a list")
    try:
        return [int(item) for item in value]
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{field_name} must contain only integer IDs") from exc


def _codex_worker_config(value: Any) -> CodexWorkerConfig:
    if value in (None, ""):
        return CodexWorkerConfig()
    if not isinstance(value, dict):
        raise ConfigError("codex_worker must be an object")
    if "extra_args" in value:
        raise ConfigError("codex_worker.extra_args is not supported; worker argv is fixed")

    sandbox = str(value.get("sandbox", "workspace-write")).strip() or "workspace-write"
    allowed_sandboxes = {"read-only", "workspace-write"}
    if sandbox not in allowed_sandboxes:
        raise ConfigError(
            "codex_worker.sandbox must be one of read-only, workspace-write; "
            f"got {sandbox!r}"
        )

    approval_policy = str(value.get("approval_policy", "never")).strip() or "never"
    if approval_policy != "never":
        raise ConfigError("codex_worker.approval_policy must be 'never' for non-interactive Discord worker")

    try:
        timeout_seconds = int(value.get("timeout_seconds", 300))
    except (TypeError, ValueError) as exc:
        raise ConfigError("codex_worker.timeout_seconds must be an integer") from exc
    if timeout_seconds <= 0:
        raise ConfigError("codex_worker.timeout_seconds must be positive")

    try:
        max_concurrent_jobs = int(value.get("max_concurrent_jobs", 1))
    except (TypeError, ValueError) as exc:
        raise ConfigError("codex_worker.max_concurrent_jobs must be an integer") from exc
    if max_concurrent_jobs != 1:
        raise ConfigError("codex_worker.max_concurrent_jobs must be 1 in v1")

    codex_path = str(value.get("codex_path", "codex")).strip() or "codex"
    cwd = str(value.get("cwd", str(Path.home()))).strip() or str(Path.home())
    run_dir = str(value.get("run_dir", str(default_var_dir() / "codex-runs"))).strip()
    if not run_dir:
        raise ConfigError("codex_worker.run_dir must be non-empty")

    return CodexWorkerConfig(
        enabled=bool(value.get("enabled", False)),
        codex_path=codex_path,
        cwd=cwd,
        model=str(value.get("model", "")).strip(),
        sandbox=sandbox,
        approval_policy=approval_policy,
        timeout_seconds=timeout_seconds,
        run_dir=run_dir,
        resume_session=bool(value.get("resume_session", True)),
        max_concurrent_jobs=max_concurrent_jobs,
    )


def _codex_commands_config(value: Any, *, fallback_project_root: str | None = None) -> CodexCommandsConfig:
    if value in (None, ""):
        return CodexCommandsConfig(project_roots=[fallback_project_root or str(Path.home())])
    if not isinstance(value, dict):
        raise ConfigError("codex_commands must be an object")

    prefixes_value = value.get("prefixes", DEFAULT_CODEX_COMMAND_PREFIXES)
    if not isinstance(prefixes_value, list):
        raise ConfigError("codex_commands.prefixes must be a list")
    prefixes = [str(item) for item in prefixes_value if str(item)]
    if not prefixes:
        raise ConfigError("codex_commands.prefixes must contain at least one prefix")
    prefixes = _normalize_command_prefixes(prefixes)

    try:
        pending_timeout_seconds = int(value.get("pending_timeout_seconds", 300))
    except (TypeError, ValueError) as exc:
        raise ConfigError("codex_commands.pending_timeout_seconds must be an integer") from exc
    if pending_timeout_seconds <= 0:
        raise ConfigError("codex_commands.pending_timeout_seconds must be positive")

    model_options = _string_options(
        value.get("model_options", DEFAULT_CODEX_MODEL_OPTIONS),
        "codex_commands.model_options",
    )
    reasoning_options = _string_options(
        value.get("reasoning_options", DEFAULT_CODEX_REASONING_OPTIONS),
        "codex_commands.reasoning_options",
    )
    project_roots = _string_options(
        value.get("project_roots", [fallback_project_root or str(Path.home())]),
        "codex_commands.project_roots",
    )

    interaction_state_path = str(
        value.get(
            "interaction_state_path",
            str(default_var_dir() / "interactions" / "pending_interactions.json"),
        )
    ).strip()
    profile_state_path = str(
        value.get(
            "profile_state_path",
            str(default_var_dir() / "interactions" / "worker_profile.json"),
        )
    ).strip()
    if not interaction_state_path:
        raise ConfigError("codex_commands.interaction_state_path must be non-empty")
    if not profile_state_path:
        raise ConfigError("codex_commands.profile_state_path must be non-empty")

    return CodexCommandsConfig(
        enabled=bool(value.get("enabled", True)),
        prefixes=prefixes,
        pending_timeout_seconds=pending_timeout_seconds,
        model_options=model_options,
        reasoning_options=reasoning_options,
        project_roots=project_roots,
        interaction_state_path=interaction_state_path,
        profile_state_path=profile_state_path,
    )


def _normalize_command_prefixes(prefixes: list[str]) -> list[str]:
    normalized: list[str] = []
    for prefix in [*DEFAULT_CODEX_COMMAND_PREFIXES, *prefixes]:
        if prefix and prefix not in normalized:
            normalized.append(prefix)
    return normalized


def _string_options(value: Any, field_name: str) -> list[str]:
    if not isinstance(value, list):
        raise ConfigError(f"{field_name} must be a list")
    options = [str(item).strip() for item in value if str(item).strip()]
    if not options:
        raise ConfigError(f"{field_name} must contain at least one value")
    return options


def is_authorized(
    config: BotConfig,
    *,
    user_id: int,
    channel_id: int | None,
    is_dm: bool = False,
) -> bool:
    if not config.allowed_user_ids:
        return False
    if user_id not in config.allowed_user_ids:
        return False
    if is_dm:
        return True
    if channel_id is None or not config.allowed_channel_ids:
        return False
    return channel_id in config.allowed_channel_ids


def truncate_for_discord(text: str, *, limit: int = DISCORD_MESSAGE_LIMIT) -> str:
    if len(text) <= limit:
        return text
    marker = "..."
    return text[: max(0, limit - len(marker))] + marker


def split_for_discord(text: str, *, limit: int = DISCORD_MESSAGE_LIMIT) -> list[str]:
    if limit < 1:
        raise ValueError("limit must be positive")
    if not text:
        return [""]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit)
        if split_at >= 0:
            split_at += 1
        else:
            split_at = remaining.rfind(" ", 0, limit)
            if split_at >= 0:
                split_at += 1
            else:
                split_at = limit
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:]
    if remaining:
        chunks.append(remaining)
    return chunks


def run_fixed_command_result(argv: list[str], *, timeout_seconds: int = 5) -> CommandResult:
    try:
        completed = subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except FileNotFoundError:
        return CommandResult(argv=argv, returncode=127, stderr=f"{argv[0]} not found")
    except subprocess.TimeoutExpired:
        return CommandResult(
            argv=argv,
            returncode=None,
            stderr=f"{argv[0]} timed out after {timeout_seconds}s",
            timed_out=True,
        )

    return CommandResult(
        argv=argv,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def run_fixed_command(argv: list[str], *, timeout_seconds: int = 5) -> str:
    return truncate_for_discord(run_fixed_command_result(argv, timeout_seconds=timeout_seconds).output_text())


def tailscale_summary() -> str:
    output = run_fixed_command(["tailscale", "status"], timeout_seconds=5)
    lines = output.splitlines()
    if not lines:
        return output
    return truncate_for_discord("\n".join(lines[:8]), limit=900)


def status_summary(config: BotConfig) -> str:
    hostname = platform.node() or "unknown-host"
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    load = _load_summary()
    tailscale = tailscale_summary()
    return truncate_for_discord(
        "\n".join(
            [
                f"host: {hostname}",
                f"time: {now}",
                f"load: {load}",
                "",
                "tailscale:",
                tailscale,
                "",
                "worker:",
                f"enabled: {str(config.codex_worker.enabled).lower()}",
                f"cwd: {config.codex_worker.cwd}",
            ]
        )
    )


def _load_summary() -> str:
    try:
        one, five, fifteen = __import__("os").getloadavg()
        return f"{one:.2f} {five:.2f} {fifteen:.2f}"
    except (AttributeError, OSError):
        return run_fixed_command(["uptime"], timeout_seconds=3)
