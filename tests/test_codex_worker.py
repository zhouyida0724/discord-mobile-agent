import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from discord_mobile_agent import core
from discord_mobile_agent.codex_worker import CodexWorker, _find_session_id


class CodexWorkerTests(unittest.TestCase):
    def test_first_run_uses_fixed_argv_stdin_shell_false_and_records_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls = []

            def fake_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                calls.append(
                    {
                        "argv": argv,
                        "stdin_text": stdin_text,
                        "timeout_seconds": timeout_seconds,
                        "stdout_path": stdout_path,
                        "stderr_path": stderr_path,
                        "shell": shell,
                    }
                )
                stdout_path.write_text(
                    json.dumps({"type": "session_config", "session_id": "session-123"}) + "\n",
                    encoding="utf-8",
                )
                stderr_path.write_text("", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            run_dir = Path(tmpdir) / "var" / "codex-runs"
            config = core.CodexWorkerConfig(
                enabled=True,
                codex_path="/usr/local/bin/codex",
                cwd="/workspace/default-project",
                model="gpt-test",
                sandbox="workspace-write",
                approval_policy="never",
                timeout_seconds=123,
                run_dir=str(run_dir),
                resume_session=True,
                max_concurrent_jobs=1,
            )
            worker = CodexWorker(config, runner=fake_runner)

            result = worker.run("hello from discord")

            self.assertTrue(result.ok)
            self.assertEqual(result.last_message, "Codex worker completed without a final message.")
            self.assertEqual(calls[0]["stdin_text"], "hello from discord")
            self.assertFalse(calls[0]["shell"])
            self.assertEqual(calls[0]["timeout_seconds"], 123)
            self.assertEqual(
                calls[0]["argv"],
                [
                    "/usr/local/bin/codex",
                    "exec",
                    "--json",
                    "--output-last-message",
                    str(result.run_dir / "last_message.txt"),
                    "-C",
                    "/workspace/default-project",
                    "-s",
                    "workspace-write",
                    "--skip-git-repo-check",
                    "-c",
                    'approval_policy="never"',
                    "-m",
                    "gpt-test",
                    "-",
                ],
            )
            self.assertEqual((result.run_dir / "request.txt").read_text(encoding="utf-8"), "hello from discord")
            self.assertTrue((result.run_dir / "stdout.jsonl").exists())
            self.assertTrue((result.run_dir / "stderr.txt").exists())
            self.assertTrue((result.run_dir / "last_message.txt").exists())
            status = json.loads((result.run_dir / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["status"], "completed")
            state = json.loads((Path(tmpdir) / "var" / "codex-worker-state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["session_id"], "session-123")

    def test_model_and_reasoning_overrides_control_argv_without_mutating_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls = []

            def fake_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                calls.append(argv)
                stdout_path.write_text("", encoding="utf-8")
                stderr_path.write_text("", encoding="utf-8")
                Path(argv[argv.index("--output-last-message") + 1]).write_text("ok", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            worker = CodexWorker(
                core.CodexWorkerConfig(
                    enabled=True,
                    model="configured-model",
                    run_dir=str(Path(tmpdir) / "runs"),
                    resume_session=False,
                ),
                runner=fake_runner,
            )

            with_override = worker.run(
                "use override",
                model_override="gpt-5.4",
                reasoning_override="high",
                sandbox_override="read-only",
            )
            with_default = worker.run("use default", model_override="", reasoning_override="")

            self.assertTrue(with_override.ok)
            self.assertIn("-m", with_override.argv)
            self.assertIn("gpt-5.4", with_override.argv)
            self.assertIn('model_reasoning_effort="high"', with_override.argv)
            self.assertEqual(with_override.argv[with_override.argv.index("-s") + 1], "read-only")
            self.assertTrue(with_default.ok)
            self.assertNotIn("-m", with_default.argv)
            self.assertNotIn('model_reasoning_effort="high"', with_default.argv)
            self.assertEqual(worker.config.model, "configured-model")

    def test_cwd_override_controls_worker_argv_without_mutating_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            def fake_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                stdout_path.write_text("", encoding="utf-8")
                stderr_path.write_text("", encoding="utf-8")
                Path(argv[argv.index("--output-last-message") + 1]).write_text("ok", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            worker = CodexWorker(
                core.CodexWorkerConfig(
                    enabled=True,
                    cwd="/workspace/default-project",
                    run_dir=str(Path(tmpdir) / "runs"),
                    resume_session=False,
                ),
                runner=fake_runner,
            )

            result = worker.run("use project", cwd_override="/workspace/selected-project")

            self.assertTrue(result.ok)
            self.assertEqual(result.argv[result.argv.index("-C") + 1], "/workspace/selected-project")
            self.assertEqual(worker.config.cwd, "/workspace/default-project")

    def test_extract_session_id_supports_codex_jsonl_event_shapes(self):
        cases = [
            ({"type": "session_meta", "payload": {"id": "session-meta-id"}}, "session-meta-id"),
            ({"type": "thread.started", "thread_id": "019e1206-680c-7910-b293-fa4d05a49424"}, "019e1206-680c-7910-b293-fa4d05a49424"),
            ({"type": "event", "payload": {"sessionId": "camel-session-id"}}, "camel-session-id"),
            ({"type": "event", "payload": {"session_id": "snake-session-id"}}, "snake-session-id"),
        ]
        for event, expected in cases:
            with self.subTest(event=event):
                self.assertEqual(_find_session_id(event), expected)

    def test_first_real_thread_started_event_saves_stable_worker_state_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir) / "var" / "codex-runs"

            def fake_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                stdout_path.write_text(
                    json.dumps({"type": "thread.started", "thread_id": "019e1206-680c-7910-b293-fa4d05a49424"}) + "\n",
                    encoding="utf-8",
                )
                stderr_path.write_text("", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            worker = CodexWorker(
                core.CodexWorkerConfig(enabled=True, run_dir=str(run_dir), resume_session=True),
                runner=fake_runner,
            )

            result = worker.run("remember this")

            self.assertTrue(result.ok)
            self.assertEqual(result.session_id, "019e1206-680c-7910-b293-fa4d05a49424")
            state = json.loads((Path(tmpdir) / "var" / "codex-worker-state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["session_id"], "019e1206-680c-7910-b293-fa4d05a49424")

    def test_resume_run_uses_saved_session_id_and_reads_last_message(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir) / "var" / "codex-runs"
            run_dir.mkdir(parents=True)
            (Path(tmpdir) / "var" / "codex-worker-state.json").write_text(
                json.dumps({"session_id": "session-abc"}),
                encoding="utf-8",
            )
            calls = []

            def fake_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                calls.append(argv)
                stdout_path.write_text("", encoding="utf-8")
                stderr_path.write_text("", encoding="utf-8")
                last_message = Path(argv[argv.index("--output-last-message") + 1])
                last_message.write_text("reply from resumed worker", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            worker = CodexWorker(
                core.CodexWorkerConfig(enabled=True, run_dir=str(run_dir), resume_session=True),
                runner=fake_runner,
            )

            result = worker.run("continue")

            self.assertTrue(result.ok)
            self.assertEqual(result.last_message, "reply from resumed worker")
            self.assertEqual(calls[0][:3], ["codex", "exec", "resume"])
            self.assertEqual(calls[0][3], "session-abc")
            self.assertNotIn("--last", calls[0])
            self.assertNotIn("tmux", calls[0])
            self.assertEqual(calls[0][-1], "-")

    def test_corrupt_state_file_is_ignored_and_replaced_by_new_session(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir) / "var" / "codex-runs"
            state_path = Path(tmpdir) / "var" / "codex-worker-state.json"
            state_path.parent.mkdir()
            state_path.write_text("{not json", encoding="utf-8")
            calls = []

            def fake_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                calls.append(argv)
                stdout_path.write_text(
                    json.dumps({"type": "thread.started", "thread_id": "new-session"}) + "\n",
                    encoding="utf-8",
                )
                stderr_path.write_text("", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            worker = CodexWorker(
                core.CodexWorkerConfig(enabled=True, run_dir=str(run_dir), resume_session=True),
                runner=fake_runner,
            )

            result = worker.run("recover state")

            self.assertTrue(result.ok)
            self.assertEqual(calls[0][:2], ["codex", "exec"])
            self.assertNotEqual(calls[0][:3], ["codex", "exec", "resume"])
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8"))["session_id"], "new-session")

    def test_failure_and_timeout_are_recorded_with_run_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            def failing_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                stdout_path.write_text("", encoding="utf-8")
                stderr_path.write_text("boom", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 2)

            worker = CodexWorker(
                core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "runs")),
                runner=failing_runner,
            )

            failed = worker.run("bad request")

            self.assertFalse(failed.ok)
            self.assertIn("exited with code 2", failed.error)
            self.assertIn(failed.run_id, failed.error)
            status = json.loads((failed.run_dir / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["status"], "failed")

            def timeout_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                raise subprocess.TimeoutExpired(argv, timeout_seconds)

            timeout_worker = CodexWorker(
                core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "timeout-runs"), timeout_seconds=7),
                runner=timeout_runner,
            )

            timed_out = timeout_worker.run("slow request")

            self.assertFalse(timed_out.ok)
            self.assertTrue(timed_out.timed_out)
            self.assertIn("timed out after 7s", timed_out.error)

    def test_success_without_session_id_records_note_and_continues(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            def fake_runner(argv, *, stdin_text, timeout_seconds, stdout_path, stderr_path, shell):
                stdout_path.write_text(json.dumps({"type": "message", "content": "ok"}) + "\n", encoding="utf-8")
                stderr_path.write_text("", encoding="utf-8")
                Path(argv[argv.index("--output-last-message") + 1]).write_text("reply", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            worker = CodexWorker(
                core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "runs")),
                runner=fake_runner,
            )

            result = worker.run("no session id")

            self.assertTrue(result.ok)
            status = json.loads((result.run_dir / "status.json").read_text(encoding="utf-8"))
            self.assertIn("session id was not found", status["notes"][0])
            self.assertFalse((Path(tmpdir) / "codex-worker-state.json").exists())


if __name__ == "__main__":
    unittest.main()
