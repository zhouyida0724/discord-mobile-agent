import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from discord_mobile_agent import commands
from discord_mobile_agent import core


def _config(tmpdir: str) -> core.BotConfig:
    return core.BotConfig(
        discord_token="x",
        allowed_user_ids=[123],
        codex_worker=core.CodexWorkerConfig(
            enabled=True,
            run_dir=str(Path(tmpdir) / "var" / "codex-runs"),
            resume_session=True,
        ),
        codex_commands=core.CodexCommandsConfig(
            enabled=True,
            prefixes=["!", "//"],
            pending_timeout_seconds=300,
            interaction_state_path=str(Path(tmpdir) / "var" / "interactions" / "pending_interactions.json"),
            profile_state_path=str(Path(tmpdir) / "var" / "interactions" / "worker_profile.json"),
            project_roots=[str(Path(tmpdir) / "project-a"), str(Path(tmpdir) / "missing-project")],
        ),
    )


class CommandParserTests(unittest.TestCase):
    def test_parse_primary_bang_prefix_and_compat_double_slash_alias(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            self.assertEqual(commands.parse_command("!status", config.codex_commands).name, "status")
            self.assertEqual(commands.parse_command("!profile 1", config.codex_commands).args, "1")
            self.assertEqual(commands.parse_command("!model", config.codex_commands).name, "model")
            for name in ("review", "diff", "new", "resume", "permissions", "mcp", "config", "init", "cwd", "projects", "mode"):
                self.assertEqual(commands.parse_command(f"!{name}", config.codex_commands).name, name)
            self.assertEqual(commands.parse_command("//model", config.codex_commands).name, "model")
            self.assertIsNone(commands.parse_command("/status", config.codex_commands))
            self.assertIsNone(commands.parse_command("hello", config.codex_commands))
            self.assertIsNone(commands.parse_command("please !help me", config.codex_commands))

    def test_unknown_command_returns_help(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            reply = commands.handle_command("!does-not-exist", config, user_id=123, channel_id=456)

            self.assertIn("!help", reply)
            self.assertIn("Unknown command", reply)


class CommandClassificationTests(unittest.TestCase):
    def test_command_classification_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            self.assertEqual(commands.command_category("help"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("status"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("worker"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("runs"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("cwd"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("model"), commands.CommandCategory.STATE_SELECT)
            self.assertEqual(commands.command_category("mode"), commands.CommandCategory.STATE_SELECT)
            self.assertEqual(commands.command_category("profile"), commands.CommandCategory.STATE_SELECT)
            self.assertEqual(commands.command_category("agent"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("projects"), commands.CommandCategory.STATE_SELECT)
            self.assertEqual(commands.command_category("resume"), commands.CommandCategory.STATE_SELECT)
            self.assertEqual(commands.command_category("permissions"), commands.CommandCategory.STATE_SELECT)
            self.assertEqual(commands.command_category("cancel"), commands.CommandCategory.CONFIRMATION)
            self.assertEqual(commands.command_category("new"), commands.CommandCategory.CONFIRMATION)
            self.assertEqual(commands.command_category("init"), commands.CommandCategory.CONFIRMATION)
            self.assertEqual(commands.command_category("review"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("diff"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("mcp"), commands.CommandCategory.READ_ONLY)
            self.assertEqual(commands.command_category("config"), commands.CommandCategory.READ_ONLY)
            self.assertIsNone(commands.handle_pending_message("1", config, user_id=123, channel_id=456))

    def test_profile_command_is_native_only_and_does_not_write_pending_state(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            reply = commands.handle_command("!profile", config, user_id=123, channel_id=456)

            self.assertIn("Discord profile selector", reply)
            self.assertFalse(Path(config.codex_commands.interaction_state_path).exists())

    def test_agent_command_is_deprecated_explanation_not_profile_selection(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            reply = commands.handle_command("!agent", config, user_id=123, channel_id=456)

            self.assertIn("does not control Codex TUI /agent", reply)
            self.assertIn("!profile", reply)
            self.assertFalse(reply.startswith("!"))
            self.assertFalse(reply.startswith("/"))

    def test_unknown_command_reply_does_not_start_with_shell_or_slash_trigger(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            reply = commands.handle_command("!does-not-exist", config, user_id=123, channel_id=456)

            self.assertIn("Unknown command", reply)
            self.assertFalse(reply.startswith("!"))
            self.assertFalse(reply.startswith("/"))

    def test_cancel_without_active_job_is_read_only_text(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            reply = commands.handle_command("!cancel", config, user_id=123, channel_id=456)

            self.assertIn("No active worker job", reply)


class CommandRenderingTests(unittest.TestCase):
    def test_help_includes_model_command(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            reply = commands.handle_command("!help", config, user_id=123, channel_id=456)

            self.assertIn("!model", reply)
            self.assertIn("!mode", reply)
            self.assertIn("!profile", reply)
            self.assertIn("model and reasoning", reply)
            self.assertIn("choose mobile worker mode preset", reply)
            self.assertNotIn("!agent - choose", reply)

    def test_active_worker_settings_preserve_profile_and_defaults_mean_no_overrides(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            commands.write_active_profile(config.codex_commands, user_id=123, channel_id=456, profile="testing")

            self.assertIsNone(commands.worker_model_override(config, user_id=123, channel_id=456))
            self.assertIsNone(commands.worker_reasoning_override(config, user_id=123, channel_id=456))

            commands.write_active_worker_settings(
                config.codex_commands,
                user_id=123,
                channel_id=456,
                model="gpt-5.4",
                reasoning="high",
            )
            self.assertEqual(commands.active_model(config.codex_commands, user_id=123, channel_id=456), "gpt-5.4")
            self.assertEqual(commands.active_reasoning(config.codex_commands, user_id=123, channel_id=456), "high")
            self.assertEqual(commands.worker_model_override(config, user_id=123, channel_id=456), "gpt-5.4")
            self.assertEqual(commands.worker_reasoning_override(config, user_id=123, channel_id=456), "high")
            self.assertEqual(commands.active_profile(config.codex_commands, user_id=123, channel_id=456), "testing")

            commands.write_active_worker_settings(
                config.codex_commands,
                user_id=123,
                channel_id=456,
                model="default",
                reasoning="default",
            )
            self.assertEqual(commands.active_model(config.codex_commands, user_id=123, channel_id=456), "default")
            self.assertEqual(commands.active_reasoning(config.codex_commands, user_id=123, channel_id=456), "default")
            self.assertEqual(commands.worker_model_override(config, user_id=123, channel_id=456), "")
            self.assertEqual(commands.worker_reasoning_override(config, user_id=123, channel_id=456), "")

    def test_worker_summary_includes_state_and_active_profile_without_token(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            state_path = Path(tmpdir) / "var" / "codex-worker-state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(json.dumps({"session_id": "session-123"}), encoding="utf-8")
            commands.write_active_profile(config.codex_commands, user_id=123, channel_id=456, profile="testing")

            reply = commands.handle_command("!worker", config, user_id=123, channel_id=456)

            self.assertIn("enabled: true", reply)
            self.assertIn("resume_session: true", reply)
            self.assertIn("session_id: session-123", reply)
            self.assertIn("active_mode: default", reply)
            self.assertIn("active_profile: testing", reply)
            self.assertIn("active_model: default", reply)
            self.assertIn("active_reasoning: default", reply)
            self.assertIn("active_sandbox: workspace-write", reply)
            self.assertNotIn("discord_token", reply)
            self.assertNotIn("PASTE", reply)

    def test_safe_config_text_does_not_leak_token_or_proxy_secret(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="TEST_TOKEN_SHOULD_NOT_APPEAR",
                proxy_url="http://example.invalid:7890",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "runs")),
                codex_commands=core.CodexCommandsConfig(
                    profile_state_path=str(Path(tmpdir) / "profiles.json"),
                    project_roots=[str(Path(tmpdir) / "project")],
                ),
            )

            reply = commands.config_text(config, user_id=123, channel_id=456)

            self.assertIn("worker_enabled: true", reply)
            self.assertIn("prefixes:", reply)
            self.assertIn("configured_cwd:", reply)
            self.assertIn("active_cwd:", reply)
            self.assertIn("active_mode:", reply)
            self.assertNotIn("TEST_TOKEN_SHOULD_NOT_APPEAR", reply)
            self.assertNotIn("example.invalid", reply)
            self.assertNotIn("proxy_url", reply)

    def test_cwd_display_includes_active_configured_exists_git_and_session(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            active = Path(tmpdir) / "project-a"
            active.mkdir()
            config = _config(tmpdir)
            state_path = Path(config.codex_worker.run_dir).parent / "codex-worker-state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(json.dumps({"session_id": "session-123"}), encoding="utf-8")
            commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(active))

            calls = []

            def fake_runner(argv, *, cwd, timeout_seconds):
                calls.append({"argv": argv, "cwd": cwd})
                return core.CommandResult(argv=argv, returncode=0, stdout="true\n", stderr="")

            reply = commands.handle_command("!cwd", config, user_id=123, channel_id=456, runner=fake_runner)

            self.assertIn(f"configured_cwd: {config.codex_worker.cwd}", reply)
            self.assertIn(f"active_cwd: {active}", reply)
            self.assertIn("active_cwd_exists: true", reply)
            self.assertIn("active_cwd_git_repo: true", reply)
            self.assertIn("session_id: session-123", reply)
            self.assertEqual(calls[0]["cwd"], str(active))

    def test_project_roots_filters_missing_directories(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            config = _config(tmpdir)

            self.assertEqual(commands.valid_project_roots(config), [str(project)])

    def test_active_cwd_rejects_non_whitelisted_path_and_preserves_existing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            outside = Path(tmpdir) / "outside"
            outside.mkdir()
            config = _config(tmpdir)

            commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(project))

            with self.assertRaises(ValueError):
                commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(outside))
            self.assertEqual(commands.active_cwd(config, user_id=123, channel_id=456), str(project))

    def test_mode_presets_write_active_mode_profile_and_sandbox_without_touching_model_reasoning_cwd(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            commands.write_active_worker_settings(
                config.codex_commands,
                user_id=123,
                channel_id=456,
                model="gpt-5.4",
                reasoning="high",
            )
            commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(project))

            expected = {
                "safe": ("read-only", "research"),
                "dev": ("workspace-write", "coding"),
                "auto": ("workspace-write", "execution"),
                "research": ("read-only", "research"),
            }
            for mode, (sandbox, profile) in expected.items():
                with self.subTest(mode=mode):
                    commands.write_active_mode(config.codex_commands, user_id=123, channel_id=456, mode=mode)
                    self.assertEqual(commands.active_mode(config.codex_commands, user_id=123, channel_id=456), mode)
                    self.assertEqual(commands.active_sandbox(config.codex_commands, user_id=123, channel_id=456), sandbox)
                    self.assertEqual(commands.active_profile(config.codex_commands, user_id=123, channel_id=456), profile)
                    self.assertEqual(commands.active_model(config.codex_commands, user_id=123, channel_id=456), "gpt-5.4")
                    self.assertEqual(commands.active_reasoning(config.codex_commands, user_id=123, channel_id=456), "high")
                    self.assertEqual(commands.active_cwd(config, user_id=123, channel_id=456), str(project))

    def test_permissions_override_sandbox_after_mode_but_keeps_active_mode_label(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            commands.write_active_mode(config.codex_commands, user_id=123, channel_id=456, mode="safe")
            commands.write_active_sandbox(config.codex_commands, user_id=123, channel_id=456, sandbox="workspace-write")

            self.assertEqual(commands.active_mode(config.codex_commands, user_id=123, channel_id=456), "safe")
            self.assertEqual(commands.active_sandbox(config.codex_commands, user_id=123, channel_id=456), "workspace-write")
            self.assertEqual(commands.worker_sandbox_override(config, user_id=123, channel_id=456), "workspace-write")

    def test_diff_review_and_mcp_use_fixed_argv_shell_false_and_redact_secrets(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(project))
            calls = []

            def fake_runner(argv, *, cwd, timeout_seconds):
                calls.append({"argv": argv, "cwd": cwd, "timeout_seconds": timeout_seconds})
                if argv == ["git", "rev-parse", "--is-inside-work-tree"]:
                    return core.CommandResult(argv=argv, returncode=0, stdout="true\n", stderr="")
                return core.CommandResult(argv=argv, returncode=0, stdout="ok token=SECRET", stderr="")

            diff = commands.diff_text(config, user_id=123, channel_id=456, runner=fake_runner)
            review = commands.review_text(config, user_id=123, channel_id=456, runner=fake_runner)
            mcp = commands.mcp_text(config, user_id=123, channel_id=456, runner=fake_runner)

            self.assertEqual(calls[0]["argv"], ["git", "rev-parse", "--is-inside-work-tree"])
            self.assertEqual(calls[1]["argv"], ["git", "status", "--short"])
            self.assertEqual(calls[2]["argv"], ["git", "diff", "--stat"])
            self.assertEqual(calls[3]["argv"], ["git", "diff", "--"])
            self.assertEqual(calls[4]["argv"], ["git", "rev-parse", "--is-inside-work-tree"])
            self.assertEqual(calls[5]["argv"], ["codex", "review", "--uncommitted"])
            self.assertEqual(calls[6]["argv"], ["codex", "mcp", "list"])
            self.assertTrue(all(call["cwd"] == str(project) for call in calls))
            self.assertIn("[redacted]", diff)
            self.assertIn("[redacted]", review)
            self.assertIn("[redacted]", mcp)

    def test_diff_clean_git_repo_reports_clean_without_generic_success_messages(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(project))

            def fake_runner(argv, *, cwd, timeout_seconds):
                if argv == ["git", "rev-parse", "--is-inside-work-tree"]:
                    return core.CommandResult(argv=argv, returncode=0, stdout="true\n", stderr="")
                return core.CommandResult(argv=argv, returncode=0, stdout="", stderr="")

            diff = commands.diff_text(config, user_id=123, channel_id=456, runner=fake_runner)

            self.assertEqual(diff, f"Git status for {project}: clean working tree.")
            self.assertNotIn("git exited with code 0", diff)

    def test_diff_omits_empty_success_sections_but_keeps_content_and_errors(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(project))

            def fake_runner(argv, *, cwd, timeout_seconds):
                if argv == ["git", "rev-parse", "--is-inside-work-tree"]:
                    return core.CommandResult(argv=argv, returncode=0, stdout="true\n", stderr="")
                if argv == ["git", "status", "--short"]:
                    return core.CommandResult(argv=argv, returncode=0, stdout="", stderr="")
                if argv == ["git", "diff", "--stat"]:
                    return core.CommandResult(argv=argv, returncode=0, stdout="README.md | 2 +-\n", stderr="")
                return core.CommandResult(argv=argv, returncode=129, stdout="", stderr="usage: git diff --bad\n" * 80)

            diff = commands.diff_text(config, user_id=123, channel_id=456, runner=fake_runner)

            self.assertIn(f"Git status for {project}:", diff)
            self.assertIn("[diff stat]", diff)
            self.assertIn("README.md | 2 +-", diff)
            self.assertIn("[diff error]", diff)
            self.assertIn("git diff failed with code 129", diff)
            self.assertNotIn("[status]\n", diff)
            self.assertNotIn("usage: git diff --bad", diff)

    def test_diff_and_review_return_concise_message_outside_git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            long_usage = "fatal: not a git repository\n" + ("git diff usage\n" * 200)
            calls = []

            def fake_runner(argv, *, cwd, timeout_seconds):
                calls.append(argv)
                if argv == ["git", "rev-parse", "--is-inside-work-tree"]:
                    return core.CommandResult(argv=argv, returncode=128, stdout="", stderr=long_usage)
                raise AssertionError(f"unexpected command after git repo check: {argv}")

            diff = commands.diff_text(config, runner=fake_runner)
            review = commands.review_text(config, runner=fake_runner)

            self.assertEqual(calls, [
                ["git", "rev-parse", "--is-inside-work-tree"],
                ["git", "rev-parse", "--is-inside-work-tree"],
            ])
            self.assertIn("Not a git repository", diff)
            self.assertIn(config.codex_worker.cwd, diff)
            self.assertNotIn("git diff usage", diff)
            self.assertIn("Not a git repository", review)
            self.assertNotIn("git diff usage", review)

    def test_generate_init_draft_writes_only_under_init_drafts_and_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cwd = Path(tmpdir) / "cwd"
            cwd.mkdir()
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(
                    enabled=True,
                    cwd=str(cwd),
                    run_dir=str(Path(tmpdir) / "var" / "codex-runs"),
                ),
                codex_commands=core.CodexCommandsConfig(
                    profile_state_path=str(Path(tmpdir) / "var" / "interactions" / "worker_profile.json"),
                ),
            )

            def fake_runner(argv, *, cwd, timeout_seconds):
                output_arg = argv[argv.index("--output-last-message") + 1]
                Path(output_arg).parent.mkdir(parents=True, exist_ok=True)
                Path(output_arg).write_text("token=SECRET\n# Draft\n", encoding="utf-8")
                return core.CommandResult(argv=argv, returncode=0, stdout="token=SECRET", stderr="")

            draft_path = commands.generate_init_draft(config, runner=fake_runner)

            self.assertEqual(draft_path.name, "AGENTS.md")
            self.assertIn("init-drafts", draft_path.parts)
            self.assertTrue(draft_path.is_relative_to(Path(tmpdir) / "var" / "init-drafts"))
            self.assertFalse((cwd / "AGENTS.md").exists())
            self.assertNotIn("SECRET", draft_path.read_text(encoding="utf-8"))

    def test_session_candidates_and_state_mutations(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            state_path = Path(config.codex_worker.run_dir).parent / "codex-worker-state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(json.dumps({"session_id": "current-session"}), encoding="utf-8")
            run_dir = Path(config.codex_worker.run_dir) / "run-1"
            run_dir.mkdir(parents=True)
            (run_dir / "status.json").write_text(json.dumps({"session_id": "status-session"}), encoding="utf-8")
            (run_dir / "stdout.jsonl").write_text(json.dumps({"type": "thread.started", "thread_id": "thread-session"}) + "\n", encoding="utf-8")

            candidates = commands.resume_session_candidates(config)
            self.assertEqual(candidates[:3], ["current-session", "status-session", "thread-session"])

            commands.write_worker_session(config, "chosen-session")
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8"))["session_id"], "chosen-session")
            commands.reset_worker_session(config)
            self.assertFalse(state_path.exists())

    def test_permissions_state_controls_active_sandbox(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            commands.write_active_sandbox(config.codex_commands, user_id=123, channel_id=456, sandbox="read-only")

            self.assertEqual(commands.active_sandbox(config.codex_commands, user_id=123, channel_id=456), "read-only")
            self.assertEqual(commands.worker_sandbox_override(config, user_id=123, channel_id=456), "read-only")

    def test_runs_lists_recent_five_statuses_by_mtime(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            run_dir = Path(config.codex_worker.run_dir)
            run_dir.mkdir(parents=True)
            for index in range(6):
                item = run_dir / f"run-{index}"
                item.mkdir()
                (item / "status.json").write_text(
                    json.dumps({"run_id": f"run-{index}", "status": f"status-{index}"}),
                    encoding="utf-8",
                )

            reply = commands.handle_command("!runs", config, user_id=123, channel_id=456)

            self.assertIn("run-5 status-5", reply)
            self.assertIn("run-1 status-1", reply)
            self.assertNotIn("run-0 status-0", reply)


if __name__ == "__main__":
    unittest.main()
