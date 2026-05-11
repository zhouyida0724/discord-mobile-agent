from __future__ import annotations

import json
import subprocess
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import core


Runner = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class CodexWorkerResult:
    ok: bool
    run_id: str
    run_dir: Path
    last_message: str = ""
    error: str = ""
    session_id: str = ""
    returncode: int | None = None
    timed_out: bool = False
    argv: list[str] | None = None


class CodexWorker:
    def __init__(
        self,
        config: core.CodexWorkerConfig,
        *,
        runner: Runner | None = None,
    ):
        self.config = config
        self.runner = runner or _run_subprocess
        self.base_run_dir = Path(config.run_dir)
        self.state_path = self.base_run_dir.parent / "codex-worker-state.json"
        self.legacy_state_path = self.base_run_dir / "worker_state.json"
        self._lock = threading.Lock()
        self._cancel_requested = threading.Event()
        self._process_lock = threading.Lock()
        self._current_process: subprocess.Popen[str] | None = None
        self._current_run_id = ""
        if runner is None:
            self.runner = self._run_subprocess

    def current_run_id(self) -> str:
        return self._current_run_id

    def cancel_current(self) -> bool:
        self._cancel_requested.set()
        with self._process_lock:
            process = self._current_process
            if process is None or process.poll() is not None:
                return False
            process.terminate()
            return True

    def run(
        self,
        text: str,
        *,
        model_override: str | None = None,
        reasoning_override: str | None = None,
        sandbox_override: str | None = None,
        cwd_override: str | None = None,
    ) -> CodexWorkerResult:
        if not self._lock.acquire(blocking=False):
            self.base_run_dir.mkdir(parents=True, exist_ok=True)
            run_id = _new_run_id()
            run_dir = self.base_run_dir / run_id
            run_dir.mkdir(parents=True, exist_ok=False)
            (run_dir / "request.txt").write_text(text, encoding="utf-8")
            (run_dir / "stdout.jsonl").touch()
            (run_dir / "stderr.txt").touch()
            (run_dir / "last_message.txt").touch()
            error = f"codex worker is busy; max_concurrent_jobs={self.config.max_concurrent_jobs}"
            _write_status(
                run_dir / "status.json",
                {
                    "run_id": run_id,
                    "status": "failed",
                    "started_at": _utc_now(),
                    "finished_at": _utc_now(),
                    "error": error,
                },
            )
            return CodexWorkerResult(
                ok=False,
                run_id=run_id,
                run_dir=run_dir,
                error=error,
            )
        try:
            self._cancel_requested.clear()
            return self._run_locked(
                text,
                model_override=model_override,
                reasoning_override=reasoning_override,
                sandbox_override=sandbox_override,
                cwd_override=cwd_override,
            )
        finally:
            self._lock.release()

    def _run_locked(
        self,
        text: str,
        *,
        model_override: str | None = None,
        reasoning_override: str | None = None,
        sandbox_override: str | None = None,
        cwd_override: str | None = None,
    ) -> CodexWorkerResult:
        self.base_run_dir.mkdir(parents=True, exist_ok=True)
        run_id = _new_run_id()
        self._current_run_id = run_id
        run_dir = self.base_run_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=False)

        request_path = run_dir / "request.txt"
        stdout_path = run_dir / "stdout.jsonl"
        stderr_path = run_dir / "stderr.txt"
        last_message_path = run_dir / "last_message.txt"
        status_path = run_dir / "status.json"

        request_path.write_text(text, encoding="utf-8")
        stdout_path.touch()
        stderr_path.touch()
        last_message_path.touch()

        prior_session_id = self._read_session_id()
        argv = self._build_argv(
            last_message_path,
            prior_session_id,
            model_override=model_override,
            reasoning_override=reasoning_override,
            sandbox_override=sandbox_override,
            cwd_override=cwd_override,
        )
        started_at = _utc_now()
        _write_status(
            status_path,
            {
                "run_id": run_id,
                "status": "running",
                "started_at": started_at,
                "argv": argv,
                "resume_session_id": prior_session_id,
            },
        )

        timed_out = False
        returncode: int | None = None
        error = ""
        notes: list[str] = []
        try:
            completed = self.runner(
                argv,
                stdin_text=text,
                timeout_seconds=self.config.timeout_seconds,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                shell=False,
            )
            returncode = completed.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            error = f"codex worker run {run_id} timed out after {self.config.timeout_seconds}s"
        except FileNotFoundError:
            returncode = 127
            error = f"codex worker executable not found: {self.config.codex_path}"
            stderr_path.write_text(error, encoding="utf-8")
        except Exception as exc:  # pragma: no cover - defensive boundary for Discord handler.
            returncode = 1
            error = f"codex worker run {run_id} failed before completion: {exc}"
            stderr_path.write_text(error, encoding="utf-8")

        session_id = self._extract_session_id(stdout_path)
        if session_id:
            self._write_state(session_id)
        elif returncode == 0 and self.config.resume_session:
            notes.append("session id was not found in stdout.jsonl")

        last_message = _read_text(last_message_path).strip()
        ok = returncode == 0 and not timed_out
        if ok and not last_message:
            last_message = "Codex worker completed without a final message."
        if not ok and not error:
            stderr = _read_text(stderr_path).strip()
            detail = f": {stderr}" if stderr else ""
            resume_detail = f" while resuming session {prior_session_id}" if prior_session_id else ""
            error = f"codex worker run {run_id}{resume_detail} exited with code {returncode}{detail}"

        _write_status(
            status_path,
            {
                "run_id": run_id,
                "status": "completed" if ok else "failed",
                "started_at": started_at,
                "finished_at": _utc_now(),
                "argv": argv,
                "returncode": returncode,
                "timed_out": timed_out,
                "session_id": session_id,
                "resume_session_id": prior_session_id,
                "error": error,
                "notes": notes,
            },
        )

        self._current_run_id = ""
        return CodexWorkerResult(
            ok=ok,
            run_id=run_id,
            run_dir=run_dir,
            last_message=last_message,
            error=error,
            session_id=session_id,
            returncode=returncode,
            timed_out=timed_out,
            argv=argv,
        )

    def _build_argv(
        self,
        last_message_path: Path,
        session_id: str,
        *,
        model_override: str | None = None,
        reasoning_override: str | None = None,
        sandbox_override: str | None = None,
        cwd_override: str | None = None,
    ) -> list[str]:
        model = self.config.model if model_override is None else model_override
        reasoning = "" if reasoning_override is None else reasoning_override
        sandbox = self.config.sandbox if sandbox_override is None else sandbox_override
        cwd = self.config.cwd if cwd_override is None else cwd_override
        if self.config.resume_session and session_id:
            argv = [
                self.config.codex_path,
                "exec",
                "resume",
                session_id,
                "--json",
                "--output-last-message",
                str(last_message_path),
                "--skip-git-repo-check",
                "-c",
                _approval_config_value(self.config.approval_policy),
            ]
            if model:
                argv.extend(["-m", model])
            if reasoning:
                argv.extend(["-c", _reasoning_config_value(reasoning)])
            argv.append("-")
            return argv

        argv = [
            self.config.codex_path,
            "exec",
            "--json",
            "--output-last-message",
            str(last_message_path),
            "-C",
            cwd,
            "-s",
            sandbox,
            "--skip-git-repo-check",
            "-c",
            _approval_config_value(self.config.approval_policy),
        ]
        if model:
            argv.extend(["-m", model])
        if reasoning:
            argv.extend(["-c", _reasoning_config_value(reasoning)])
        argv.append("-")
        return argv

    def _read_session_id(self) -> str:
        if not self.config.resume_session:
            return ""
        if self.state_path.exists():
            return self._read_state_file(self.state_path)
        if self.legacy_state_path.exists():
            return self._read_state_file(self.legacy_state_path)
        return ""

    @staticmethod
    def _read_state_file(path: Path) -> str:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return ""
        return str(data.get("session_id", "")).strip()

    def _write_state(self, session_id: str) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps(
                {
                    "session_id": session_id,
                    "updated_at": _utc_now(),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _extract_session_id(stdout_path: Path) -> str:
        for line in stdout_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            found = _find_session_id(event)
            if found:
                return found
        return ""

    def _run_subprocess(
        self,
        argv: list[str],
        *,
        stdin_text: str,
        timeout_seconds: int,
        stdout_path: Path,
        stderr_path: Path,
        shell: bool,
    ) -> subprocess.CompletedProcess:
        with stdout_path.open("w", encoding="utf-8") as stdout_handle:
            with stderr_path.open("w", encoding="utf-8") as stderr_handle:
                process = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE,
                    text=True,
                    stdout=stdout_handle,
                    stderr=stderr_handle,
                    shell=shell,
                )
                with self._process_lock:
                    self._current_process = process
                try:
                    process.communicate(input=stdin_text, timeout=timeout_seconds)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
                finally:
                    with self._process_lock:
                        if self._current_process is process:
                            self._current_process = None
                return subprocess.CompletedProcess(argv, process.returncode)


def _run_subprocess(
    argv: list[str],
    *,
    stdin_text: str,
    timeout_seconds: int,
    stdout_path: Path,
    stderr_path: Path,
    shell: bool,
) -> subprocess.CompletedProcess:
    with stdout_path.open("w", encoding="utf-8") as stdout_handle:
        with stderr_path.open("w", encoding="utf-8") as stderr_handle:
            return subprocess.run(
                argv,
                input=stdin_text,
                text=True,
                stdout=stdout_handle,
                stderr=stderr_handle,
                timeout=timeout_seconds,
                check=False,
                shell=shell,
            )


def _find_session_id(value: Any) -> str:
    if isinstance(value, dict):
        event_type = str(value.get("type", ""))
        payload = value.get("payload")
        if event_type == "session_meta" and isinstance(payload, dict):
            raw = payload.get("id")
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
        for key in ("session_id", "sessionId", "thread_id", "threadId"):
            raw = value.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
        for nested in value.values():
            found = _find_session_id(nested)
            if found:
                return found
    if isinstance(value, list):
        for nested in value:
            found = _find_session_id(nested)
            if found:
                return found
    return ""


def _approval_config_value(approval_policy: str) -> str:
    return f'approval_policy="{approval_policy}"'


def _reasoning_config_value(reasoning_effort: str) -> str:
    return f'model_reasoning_effort="{reasoning_effort}"'


def _new_run_id() -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    return f"{timestamp}-{uuid.uuid4().hex[:8]}"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _write_status(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
