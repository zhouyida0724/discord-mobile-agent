from __future__ import annotations

import json
import platform
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DISCORD_MESSAGE_LIMIT = 1900
MAX_TMUX_CAPTURE_LINES = 120
DEFAULT_REPLY_FALLBACK_LINES = 80
MAX_CODEX_REPLY_CAPTURE_LINES = 1000
DEFAULT_CODEX_REPLY_CAPTURE_LINES = 500
DEFAULT_CODEX_STREAM_CAPTURE_MAX_BYTES = 512 * 1024
DEFAULT_CODEX_SUBMIT_KEY = "Enter"
DEFAULT_CODEX_SUBMIT_DELAY_SECONDS = 0.15
DEFAULT_CODEX_COMMAND_PREFIXES = ["!", "//"]
DEFAULT_CODEX_MODEL_OPTIONS = ["default", "gpt-5.5", "gpt-5.4", "gpt-5.4-mini"]
DEFAULT_CODEX_REASONING_OPTIONS = ["default", "low", "medium", "high", "xhigh"]
TMUX_CODEX_BUFFER_NAME = "discord-mobile-agent-codex-bridge"
CODEX_PIPE_LOG_FILENAME = "codex-pane.log"
CODEX_PIPE_LOG_MAX_BYTES = 5 * 1024 * 1024
CODEX_PIPE_LOG_KEEP_BYTES = 1 * 1024 * 1024
CODEX_SUBMIT_KEY_ALIASES = {
    "c-j": "C-j",
    "lf": "C-j",
    "enter": "Enter",
    "c-m": "C-m",
    "cr": "C-m",
}
ANSI_ESCAPE_RE = re.compile(
    r"""
    \x1B
    (?:
        \[[0-?]*[ -/]*[@-~]      # CSI
        |\][^\x07]*(?:\x07|\x1B\\) # OSC
        |P[^\x1B]*(?:\x1B\\)     # DCS
        |[@-Z\\-_]               # 7-bit C1
    )
    """,
    re.VERBOSE,
)
UNIQUE_MARKER_RE = re.compile(r"\b[A-Z][A-Z0-9_]{10,}\b")
CODEX_MODEL_STATUS_RE = re.compile(
    r"\b(?:gpt|o\d|codex)[-\w.]*\s+(?:low|medium|high|xhigh)\b.*\bMain \[[^\]]+\]",
    re.IGNORECASE,
)
ORPHAN_SGR_PREFIX_RE = re.compile(r"^(?:(?:\d{1,4}(?:;\d{1,4})*|(?:;\d{1,4})+)m)+")
ORPHAN_CONTROL_PREFIX_RE = re.compile(
    r"""
    ^(\s*)
    (?:
        (?:\d{1,4};)+\d{1,4}[A-Za-z]  # cursor fragments, e.g. 13;3H
        |(?:;\d{1,4})+[A-Za-z]         # SGR tail fragments, e.g. ;49m
        |\[(?:\d{1,4};)+\d{1,4}[A-Za-z] # complete CSI cursor fragments
        |\[\?\d{1,6}[A-Za-z]            # private-mode CSI fragments, e.g. [?2026l
        |\[(?:\d{1,4};)+\d{0,4}         # incomplete CSI fragments, e.g. [52;
        |\[[KJH]                         # common one-letter CSI fragments
        |\d{1,4}\s+[@-~]               # CSI final tail, e.g. 0 q
    )+
    """,
    re.VERBOSE,
)
CODEX_STREAM_TRUNCATED_TEMPLATE = (
    "\n\n[Codex stream capture truncated after {max_bytes} bytes; "
    "output exceeded local capture cap.]\n"
)


class ConfigError(Exception):
    """Raised when local bot config is missing or unsafe."""


@dataclass(frozen=True)
class LogTarget:
    name: str
    path: str


@dataclass(frozen=True)
class CodexBridgeConfig:
    enabled: bool = False
    target_tmux_pane: str = ""
    dm_plain_text_to_codex: bool = False
    submit_key: str = DEFAULT_CODEX_SUBMIT_KEY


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
class TmuxSendResult:
    ok: bool
    stage: str
    submit_key: str
    message: str


@dataclass(frozen=True)
class BotConfig:
    discord_token: str
    guild_id: int | None = None
    proxy_url: str | None = None
    allowed_user_ids: list[int] = field(default_factory=list)
    allowed_channel_ids: list[int] = field(default_factory=list)
    tmux_allowed_sessions: list[str] = field(default_factory=list)
    log_targets: list[LogTarget] = field(default_factory=list)
    codex_bridge: CodexBridgeConfig = field(default_factory=CodexBridgeConfig)
    codex_worker: CodexWorkerConfig = field(default_factory=CodexWorkerConfig)
    codex_commands: CodexCommandsConfig = field(default_factory=CodexCommandsConfig)


def default_config_path() -> Path:
    return Path.home() / ".config" / "discord-mobile-agent" / "config.json"


def package_root() -> Path:
    return Path(__file__).resolve().parents[1]


def default_var_dir() -> Path:
    return package_root() / "var"


def default_codex_pipe_log_path() -> Path:
    return default_var_dir() / CODEX_PIPE_LOG_FILENAME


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
    codex_bridge = _codex_bridge_config(raw.get("codex_bridge", {}))
    codex_worker = _codex_worker_config(raw.get("codex_worker", {}))
    codex_commands = _codex_commands_config(raw.get("codex_commands", {}), fallback_project_root=codex_worker.cwd)

    return BotConfig(
        discord_token=token,
        guild_id=parsed_guild_id,
        proxy_url=str(raw.get("proxy_url", "")).strip() or None,
        allowed_user_ids=allowed_user_ids,
        allowed_channel_ids=allowed_channel_ids,
        tmux_allowed_sessions=[str(item) for item in raw.get("tmux_allowed_sessions", [])],
        log_targets=log_targets,
        codex_bridge=codex_bridge,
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


def _codex_bridge_config(value: Any) -> CodexBridgeConfig:
    if value in (None, ""):
        return CodexBridgeConfig()
    if not isinstance(value, dict):
        raise ConfigError("codex_bridge must be an object")

    target_tmux_pane = str(value.get("target_tmux_pane", "")).strip()
    if bool(value.get("enabled", False)) and not target_tmux_pane:
        raise ConfigError("codex_bridge.target_tmux_pane must be set when codex_bridge.enabled is true")

    return CodexBridgeConfig(
        enabled=bool(value.get("enabled", False)),
        target_tmux_pane=target_tmux_pane,
        dm_plain_text_to_codex=bool(value.get("dm_plain_text_to_codex", False)),
        submit_key=normalize_codex_submit_key(value.get("submit_key", DEFAULT_CODEX_SUBMIT_KEY)),
    )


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


def normalize_codex_submit_key(value: Any) -> str:
    raw = str(value if value is not None else DEFAULT_CODEX_SUBMIT_KEY).strip()
    normalized = CODEX_SUBMIT_KEY_ALIASES.get(raw.lower())
    if normalized:
        return normalized
    allowed = "C-j/lf, Enter/enter, C-m/cr"
    raise ConfigError(f"codex_bridge.submit_key must be one of {allowed}; got {raw!r}")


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


def append_ask(path: Path, *, user_id: int, user_name: str, channel_id: int, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    item = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id,
        "user_name": user_name,
        "channel_id": channel_id,
        "text": text,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(item, ensure_ascii=False) + "\n")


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


def send_to_codex_tmux(
    text: str,
    *,
    target_tmux_pane: str,
    submit_key: str = DEFAULT_CODEX_SUBMIT_KEY,
    runner=run_fixed_command_result,
    sleeper=time.sleep,
) -> TmuxSendResult:
    normalized_submit_key = normalize_codex_submit_key(submit_key)
    buffer_result = runner(
        ["tmux", "set-buffer", "-b", TMUX_CODEX_BUFFER_NAME, text],
        timeout_seconds=5,
    )
    if not buffer_result.ok:
        return _tmux_send_failure("buffer", normalized_submit_key, buffer_result)

    paste_result = runner(
        [
            "tmux",
            "paste-buffer",
            "-t",
            target_tmux_pane,
            "-b",
            TMUX_CODEX_BUFFER_NAME,
            "-p",
        ],
        timeout_seconds=5,
    )
    if not paste_result.ok:
        return _tmux_send_failure("paste", normalized_submit_key, paste_result)

    sleeper(DEFAULT_CODEX_SUBMIT_DELAY_SECONDS)
    submit_result = runner(
        ["tmux", "send-keys", "-t", target_tmux_pane, normalized_submit_key],
        timeout_seconds=5,
    )
    if not submit_result.ok:
        return _tmux_send_failure("submit", normalized_submit_key, submit_result)

    return TmuxSendResult(
        ok=True,
        stage="complete",
        submit_key=normalized_submit_key,
        message=f"tmux send completed with submit key {normalized_submit_key}",
    )


def _tmux_send_failure(stage: str, submit_key: str, result: CommandResult) -> TmuxSendResult:
    detail = result.output_text()
    return TmuxSendResult(
        ok=False,
        stage=stage,
        submit_key=submit_key,
        message=f"tmux {stage} stage failed for key {submit_key}: {detail}",
    )


def capture_tmux_pane(
    *,
    target_tmux_pane: str,
    lines: int = DEFAULT_REPLY_FALLBACK_LINES,
    max_lines: int = MAX_TMUX_CAPTURE_LINES,
    runner=run_fixed_command,
) -> str:
    safe_max_lines = max(1, int(max_lines))
    safe_lines = max(1, min(int(lines), safe_max_lines))
    return runner(
        ["tmux", "capture-pane", "-p", "-t", target_tmux_pane, "-S", f"-{safe_lines}"],
        timeout_seconds=5,
    )


def ensure_codex_pipe_log(
    *,
    target_tmux_pane: str,
    log_path: Path | None = None,
    runner=run_fixed_command_result,
) -> CommandResult:
    path = log_path or default_codex_pipe_log_path()
    _prepare_codex_pipe_log(path)
    command = f"cat >> {shlex.quote(str(path))}"
    return runner(
        ["tmux", "pipe-pane", "-t", target_tmux_pane, command],
        timeout_seconds=5,
    )


def _prepare_codex_pipe_log(
    path: Path,
    *,
    max_bytes: int = CODEX_PIPE_LOG_MAX_BYTES,
    keep_bytes: int = CODEX_PIPE_LOG_KEEP_BYTES,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch()
        return
    if path.stat().st_size <= max_bytes:
        return

    with path.open("rb") as handle:
        handle.seek(max(0, path.stat().st_size - keep_bytes))
        tail = handle.read()
    path.write_bytes(tail)


def codex_pipe_log_offset(log_path: Path | None = None) -> int:
    path = log_path or default_codex_pipe_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch()
    return path.stat().st_size


def read_codex_pipe_log_since(
    log_path: Path,
    offset: int,
    *,
    max_bytes: int = DEFAULT_CODEX_STREAM_CAPTURE_MAX_BYTES,
) -> str:
    if not log_path.exists():
        return ""
    current_size = log_path.stat().st_size
    if current_size <= offset:
        return ""

    safe_max_bytes = max(1, int(max_bytes))
    available_bytes = current_size - offset
    read_bytes = min(available_bytes, safe_max_bytes)

    with log_path.open("rb") as handle:
        handle.seek(offset)
        data = handle.read(read_bytes)
    stream = data.decode("utf-8", errors="replace")
    if available_bytes > safe_max_bytes:
        stream += CODEX_STREAM_TRUNCATED_TEMPLATE.format(max_bytes=safe_max_bytes)
    return stream


def strip_ansi_control_sequences(text: str) -> str:
    without_ansi = ANSI_ESCAPE_RE.sub("", text)
    without_orphan_controls = _strip_orphan_control_fragments(without_ansi)
    without_backspace = _apply_backspaces(without_orphan_controls)
    normalized = without_backspace.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        char
        for char in normalized
        if char == "\n" or char == "\t" or ord(char) >= 32
    )


def _strip_orphan_control_fragments(text: str) -> str:
    return "".join(_strip_orphan_control_prefix(line) for line in text.splitlines(keepends=True))


def _strip_orphan_control_prefix(line: str) -> str:
    suffix = ""
    if line.endswith("\n"):
        line = line[:-1]
        suffix = "\n"

    previous = None
    cleaned = line
    while cleaned != previous:
        previous = cleaned
        cleaned = ORPHAN_CONTROL_PREFIX_RE.sub(r"\1", cleaned)
        cleaned = ORPHAN_SGR_PREFIX_RE.sub("", cleaned)
    return cleaned + suffix


def _apply_backspaces(text: str) -> str:
    output: list[str] = []
    for char in text:
        if char == "\b":
            if output:
                output.pop()
            continue
        output.append(char)
    return "".join(output)


def format_codex_stream_reply(
    stream_text: str,
    *,
    sent_text: str = "",
    limit: int | None = DISCORD_MESSAGE_LIMIT,
) -> str:
    cleaned = strip_ansi_control_sequences(stream_text)
    cleaned = _output_after_last_injected_text(cleaned, sent_text)
    marker = _extract_assistant_marker(cleaned, sent_text=sent_text)
    if marker:
        return _limit_text(marker, limit=limit)
    cleaned = _output_from_first_assistant_prefix(cleaned)
    reply = filter_codex_reply_lines(cleaned, sent_text=sent_text)
    if not reply:
        return ""
    return _limit_text(reply, limit=limit)


def _limit_text(text: str, *, limit: int | None) -> str:
    if limit is None:
        return text
    return truncate_for_discord(text, limit=limit)


def _output_after_last_injected_text(text: str, sent_text: str) -> str:
    if not sent_text.strip():
        return text

    lines = text.splitlines()
    start = 0
    for index, line in enumerate(lines):
        if _looks_like_injected_text(line, sent_text):
            start = index + 1
    return "\n".join(lines[start:])


def _output_from_first_assistant_prefix(text: str) -> str:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        normalized_line = _strip_orphan_sgr_prefix(line)
        if normalized_line.lstrip().startswith("• ") and not _looks_like_codex_chrome_line(normalized_line):
            return "\n".join(lines[index:])
    return text


def _extract_assistant_marker(text: str, *, sent_text: str = "") -> str:
    markers = _unique_markers(sent_text)
    if not markers:
        return ""

    for line in text.splitlines():
        line = _strip_orphan_sgr_prefix(line)
        if _looks_like_injected_text(line, sent_text):
            continue
        if _looks_like_codex_chrome_line(line):
            continue
        stripped = line.strip()
        if not stripped.startswith("•"):
            continue
        for marker in markers:
            if marker in stripped:
                return marker
    return ""


def _unique_markers(text: str) -> list[str]:
    seen: set[str] = set()
    markers: list[str] = []
    for match in UNIQUE_MARKER_RE.finditer(text):
        marker = match.group(0)
        if marker not in seen:
            seen.add(marker)
            markers.append(marker)
    return markers


def output_since_baseline(baseline: str, current: str) -> str:
    baseline_lines = _normalized_capture_lines(baseline)
    current_lines = _normalized_capture_lines(current)
    if current_lines == baseline_lines:
        return ""
    if not baseline_lines:
        return current.strip()
    if current_lines[: len(baseline_lines)] == baseline_lines:
        return "\n".join(current_lines[len(baseline_lines) :]).strip()

    anchor_end = _find_baseline_anchor_end(baseline_lines, current_lines)
    if anchor_end is not None:
        return "\n".join(current_lines[anchor_end:]).strip()

    stable_baseline_lines = _trim_mutable_capture_tail(baseline_lines)
    if stable_baseline_lines and stable_baseline_lines != baseline_lines:
        if current_lines[: len(stable_baseline_lines)] == stable_baseline_lines:
            return "\n".join(current_lines[len(stable_baseline_lines) :]).strip()
        anchor_end = _find_baseline_anchor_end(stable_baseline_lines, current_lines)
        if anchor_end is not None:
            return "\n".join(current_lines[anchor_end:]).strip()

    return ""


def _normalized_capture_lines(text: str) -> list[str]:
    return [line.rstrip() for line in text.splitlines()]


def _find_baseline_anchor_end(baseline_lines: list[str], current_lines: list[str]) -> int | None:
    max_overlap = min(len(baseline_lines), len(current_lines))
    for overlap in range(max_overlap, 1, -1):
        anchor = baseline_lines[-overlap:]
        if not _is_reliable_capture_anchor(anchor):
            continue
        for start in range(len(current_lines) - overlap, -1, -1):
            if current_lines[start : start + overlap] == anchor:
                return start + overlap

    return None


def _trim_mutable_capture_tail(lines: list[str]) -> list[str]:
    trimmed = list(lines)
    while trimmed and (not trimmed[-1].strip() or trimmed[-1].strip() == "›"):
        trimmed.pop()
    return trimmed


def _is_reliable_capture_anchor(lines: list[str]) -> bool:
    nonblank = [line.strip() for line in lines if line.strip()]
    return len(nonblank) >= 2


def _looks_like_injected_text(line: str, sent_text: str) -> bool:
    stripped_line = _strip_orphan_sgr_prefix(line).strip()
    stripped_sent = sent_text.strip()
    if not stripped_line or not stripped_sent:
        return False
    if stripped_line == stripped_sent:
        return True

    prompt_prefixes = (">", "›", "▌", "$")
    for prefix in prompt_prefixes:
        if stripped_line == f"{prefix} {stripped_sent}" or stripped_line == f"{prefix}{stripped_sent}":
            return True
    return False


def _looks_like_codex_prompt_line(line: str) -> bool:
    stripped = _strip_orphan_sgr_prefix(line).strip()
    return stripped == "›" or stripped.startswith("› ")


def _looks_like_codex_chrome_line(line: str) -> bool:
    normalized = _normalize_codex_chrome_text(line)
    if not normalized:
        return True
    if _looks_like_codex_prompt_line(normalized):
        return True
    if "esc to interrupt" in normalized and ("working" in normalized.lower() or "booting" in normalized.lower()):
        return True
    if CODEX_MODEL_STATUS_RE.search(normalized):
        return True
    if normalized.startswith("›") and "explain this codebase" in normalized.lower():
        return True
    if normalized.lower() == "explain this codebase":
        return True
    if _looks_like_working_repaint_fragment(normalized):
        return True
    return False


def _normalize_codex_chrome_text(line: str) -> str:
    stripped = _strip_orphan_sgr_prefix(line).strip()
    if stripped.startswith("•"):
        stripped = stripped[1:].strip()
    return re.sub(r"\s+", " ", stripped)


def _strip_orphan_sgr_prefix(line: str) -> str:
    return _strip_orphan_control_prefix(line)


def _looks_like_working_repaint_fragment(text: str) -> bool:
    compact = re.sub(r"[^A-Za-z]", "", text).lower()
    if not compact:
        return False
    working_repeats = compact.replace("working", "")
    if compact.startswith("working") and len(working_repeats) <= max(4, len(compact) // 3):
        return True
    return bool(re.fullmatch(r"(?:w|wo|wor|work|worki|workin|working)+", compact))


def _strip_codex_assistant_prefix(line: str) -> str:
    line = _strip_orphan_sgr_prefix(line)
    leading_len = len(line) - len(line.lstrip())
    leading = line[:leading_len]
    stripped = line[leading_len:]
    if stripped.startswith("• "):
        return leading + stripped[2:]
    return line


def filter_codex_reply_lines(text: str, *, sent_text: str = "") -> str:
    lines = text.splitlines()
    filtered: list[str] = []
    saw_reply_text = False
    for line in lines:
        line = _strip_orphan_sgr_prefix(line)
        if sent_text and _looks_like_injected_text(line, sent_text):
            continue
        if _looks_like_codex_chrome_line(line):
            continue
        if _looks_like_codex_prompt_line(line):
            if saw_reply_text:
                break
            continue
        if not line.strip() and not saw_reply_text:
            continue
        if not saw_reply_text:
            line = _strip_codex_assistant_prefix(line)
        if line.strip():
            saw_reply_text = True
        filtered.append(line)
    reply = "\n".join(filtered).strip()
    if not _has_meaningful_codex_reply(reply):
        return ""
    return reply


def _has_meaningful_codex_reply(text: str) -> bool:
    meaningful_lines = [
        line
        for line in text.splitlines()
        if line.strip() and not _looks_like_codex_chrome_line(line)
    ]
    return bool(meaningful_lines)


def format_codex_reply_capture(
    baseline: str,
    current: str,
    *,
    sent_text: str = "",
    limit: int | None = DISCORD_MESSAGE_LIMIT,
) -> str:
    new_output = output_since_baseline(baseline, current)
    if not new_output:
        return ""

    reply = filter_codex_reply_lines(new_output, sent_text=sent_text)
    if not reply:
        return ""
    return _limit_text(reply, limit=limit)


def format_codex_reply_timeout(current: str = "", *, limit: int = DISCORD_MESSAGE_LIMIT) -> str:
    return truncate_for_discord(
        "Timed out waiting for new Codex output. No historical screen capture was returned. "
        "Use /screen to inspect the current tmux pane.",
        limit=limit,
    )


def tmux_sessions(config: BotConfig) -> str:
    output = run_fixed_command(["tmux", "ls"], timeout_seconds=3)
    if "no server running" in output.lower() or "not found" in output.lower():
        return output

    lines = output.splitlines()
    if config.tmux_allowed_sessions:
        allowed = set(config.tmux_allowed_sessions)
        lines = [line for line in lines if line.split(":", 1)[0] in allowed]
        if not lines:
            return "No configured tmux sessions are currently running."

    return truncate_for_discord("\n".join(lines))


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
    tmux = tmux_sessions(config)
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
                "tmux:",
                tmux,
            ]
        )
    )


def _load_summary() -> str:
    try:
        one, five, fifteen = __import__("os").getloadavg()
        return f"{one:.2f} {five:.2f} {fifteen:.2f}"
    except (AttributeError, OSError):
        return run_fixed_command(["uptime"], timeout_seconds=3)
