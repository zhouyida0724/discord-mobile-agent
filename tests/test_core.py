import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from discord_mobile_agent import bot
from discord_mobile_agent import core


class CoreTests(unittest.TestCase):
    def test_empty_allow_lists_deny_everything(self):
        config = core.BotConfig(
            discord_token="x",
            allowed_user_ids=[],
            allowed_channel_ids=[],
        )

        self.assertFalse(core.is_authorized(config, user_id=123, channel_id=456))
        self.assertFalse(core.is_authorized(config, user_id=123, channel_id=None, is_dm=True))

    def test_guild_user_and_channel_must_both_be_allowed(self):
        config = core.BotConfig(
            discord_token="x",
            allowed_user_ids=[123],
            allowed_channel_ids=[456],
        )

        self.assertTrue(core.is_authorized(config, user_id=123, channel_id=456))
        self.assertFalse(core.is_authorized(config, user_id=999, channel_id=456))
        self.assertFalse(core.is_authorized(config, user_id=123, channel_id=999))

    def test_dm_authorization_only_requires_allowed_user(self):
        config = core.BotConfig(
            discord_token="x",
            allowed_user_ids=[123],
            allowed_channel_ids=[],
        )

        self.assertTrue(core.is_authorized(config, user_id=123, channel_id=None, is_dm=True))
        self.assertFalse(core.is_authorized(config, user_id=999, channel_id=None, is_dm=True))
        self.assertFalse(core.is_authorized(config, user_id=123, channel_id=456, is_dm=False))

    def test_append_ask_writes_jsonl_inside_var_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "var" / "ask_queue.jsonl"

            core.append_ask(
                path,
                user_id=123,
                user_name="alice",
                channel_id=456,
                text="please check training",
            )

            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            item = json.loads(lines[0])
            self.assertEqual(item["user_id"], 123)
            self.assertEqual(item["user_name"], "alice")
            self.assertEqual(item["channel_id"], 456)
            self.assertEqual(item["text"], "please check training")
            self.assertIn("timestamp", item)

    def test_truncate_for_discord_adds_marker(self):
        text = "a" * 20

        self.assertEqual(core.truncate_for_discord(text, limit=10), "aaaaaaa...")

    def test_run_fixed_command_does_not_use_shell(self):
        result = core.run_fixed_command(["/bin/echo", "hello"], timeout_seconds=2)

        self.assertEqual(result, "hello")

    def test_load_config_rejects_missing_allowed_user_ids(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(json.dumps({"discord_token": "x"}), encoding="utf-8")

            with self.assertRaises(core.ConfigError):
                core.load_config(path)

    def test_load_config_allows_empty_allowed_channel_ids_for_dm_only(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "allowed_channel_ids": [],
                    }
                ),
                encoding="utf-8",
            )

            config = core.load_config(path)

            self.assertEqual(config.allowed_user_ids, [123])
            self.assertEqual(config.allowed_channel_ids, [])

    def test_load_config_parses_codex_bridge(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_bridge": {
                            "enabled": True,
                            "target_tmux_pane": "%0",
                            "dm_plain_text_to_codex": True,
                        },
                    }
                ),
                encoding="utf-8",
            )

            config = core.load_config(path)

            self.assertTrue(config.codex_bridge.enabled)
            self.assertEqual(config.codex_bridge.target_tmux_pane, "%0")
            self.assertTrue(config.codex_bridge.dm_plain_text_to_codex)
            self.assertEqual(config.codex_bridge.submit_key, "Enter")

    def test_load_config_parses_codex_worker_defaults_and_rejects_extra_args(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_worker": {
                            "enabled": True,
                            "run_dir": str(Path(tmpdir) / "runs"),
                        },
                    }
                ),
                encoding="utf-8",
            )

            config = core.load_config(path)

            self.assertTrue(config.codex_worker.enabled)
            self.assertEqual(config.codex_worker.codex_path, "codex")
            self.assertEqual(config.codex_worker.cwd, str(Path.home()))
            self.assertEqual(config.codex_worker.model, "")
            self.assertEqual(config.codex_worker.sandbox, "workspace-write")
            self.assertEqual(config.codex_worker.approval_policy, "never")
            self.assertEqual(config.codex_worker.timeout_seconds, 300)
            self.assertTrue(config.codex_worker.resume_session)
            self.assertEqual(config.codex_worker.max_concurrent_jobs, 1)

            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_worker": {
                            "enabled": True,
                            "extra_args": ["--dangerously-bypass-approvals-and-sandbox"],
                        },
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(core.ConfigError, "extra_args"):
                core.load_config(path)

    def test_load_config_parses_codex_commands_defaults_and_overrides(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_commands": {
                            "enabled": True,
                            "prefixes": ["!", "//"],
                            "pending_timeout_seconds": 120,
                            "interaction_state_path": str(Path(tmpdir) / "pending.json"),
                            "profile_state_path": str(Path(tmpdir) / "profiles.json"),
                            "model_options": ["default", "gpt-custom"],
                            "reasoning_options": ["default", "high"],
                            "project_roots": [str(Path(tmpdir) / "project-a"), str(Path(tmpdir) / "missing")],
                        },
                    }
                ),
                encoding="utf-8",
            )

            config = core.load_config(path)

            self.assertTrue(config.codex_commands.enabled)
            self.assertEqual(config.codex_commands.prefixes, ["!", "//"])
            self.assertEqual(config.codex_commands.pending_timeout_seconds, 120)
            self.assertEqual(config.codex_commands.interaction_state_path, str(Path(tmpdir) / "pending.json"))
            self.assertEqual(config.codex_commands.profile_state_path, str(Path(tmpdir) / "profiles.json"))
            self.assertEqual(config.codex_commands.model_options, ["default", "gpt-custom"])
            self.assertEqual(config.codex_commands.reasoning_options, ["default", "high"])
            self.assertEqual(config.codex_commands.project_roots, [str(Path(tmpdir) / "project-a"), str(Path(tmpdir) / "missing")])

    def test_load_config_falls_back_project_roots_to_worker_cwd(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            cwd = Path(tmpdir) / "project"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_worker": {"enabled": True, "cwd": str(cwd)},
                        "codex_commands": {},
                    }
                ),
                encoding="utf-8",
            )

            config = core.load_config(path)

            self.assertEqual(config.codex_commands.project_roots, [str(cwd)])

    def test_load_config_rejects_empty_codex_command_select_options(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_commands": {"model_options": []},
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(core.ConfigError, "model_options"):
                core.load_config(path)

            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_commands": {"reasoning_options": []},
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(core.ConfigError, "reasoning_options"):
                core.load_config(path)

    def test_load_config_rejects_unsafe_codex_worker_sandbox_and_approval(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            base = {
                "discord_token": "x",
                "allowed_user_ids": [123],
                "codex_worker": {"enabled": True},
            }

            bad_sandbox = dict(base)
            bad_sandbox["codex_worker"] = {"enabled": True, "sandbox": "danger-full-access"}
            path.write_text(json.dumps(bad_sandbox), encoding="utf-8")
            with self.assertRaisesRegex(core.ConfigError, "codex_worker.sandbox"):
                core.load_config(path)

            bad_approval = dict(base)
            bad_approval["codex_worker"] = {"enabled": True, "approval_policy": "on-request"}
            path.write_text(json.dumps(bad_approval), encoding="utf-8")
            with self.assertRaisesRegex(core.ConfigError, "codex_worker.approval_policy"):
                core.load_config(path)

    def test_load_config_parses_codex_bridge_submit_key_aliases(self):
        aliases = {
            "C-j": "C-j",
            "lf": "C-j",
            "Enter": "Enter",
            "enter": "Enter",
            "C-m": "C-m",
            "cr": "C-m",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            for raw_key, normalized_key in aliases.items():
                with self.subTest(raw_key=raw_key):
                    path.write_text(
                        json.dumps(
                            {
                                "discord_token": "x",
                                "allowed_user_ids": [123],
                                "codex_bridge": {
                                    "enabled": True,
                                    "target_tmux_pane": "%0",
                                    "dm_plain_text_to_codex": True,
                                    "submit_key": raw_key,
                                },
                            }
                        ),
                        encoding="utf-8",
                    )

                    config = core.load_config(path)

                    self.assertEqual(config.codex_bridge.submit_key, normalized_key)

    def test_load_config_rejects_invalid_codex_bridge_submit_key(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex_bridge": {
                            "enabled": True,
                            "target_tmux_pane": "%0",
                            "submit_key": "Space",
                        },
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(core.ConfigError, "codex_bridge.submit_key"):
                core.load_config(path)

    def test_send_to_codex_tmux_pastes_via_tmux_buffer_then_default_submit_key(self):
        calls = []
        sleeps = []

        def fake_run(argv, *, timeout_seconds=5):
            calls.append((argv, timeout_seconds))
            return core.CommandResult(argv=argv, returncode=0, stdout="", stderr="")

        result = core.send_to_codex_tmux(
            "hello; rm -rf /\nwith \"quotes\"",
            target_tmux_pane="%0",
            runner=fake_run,
            sleeper=sleeps.append,
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.submit_key, "Enter")
        self.assertEqual(sleeps, [core.DEFAULT_CODEX_SUBMIT_DELAY_SECONDS])
        self.assertEqual(
            calls,
            [
                (
                    [
                        "tmux",
                        "set-buffer",
                        "-b",
                        "discord-mobile-agent-codex-bridge",
                        "hello; rm -rf /\nwith \"quotes\"",
                    ],
                    5,
                ),
                (
                    [
                        "tmux",
                        "paste-buffer",
                        "-t",
                        "%0",
                        "-b",
                        "discord-mobile-agent-codex-bridge",
                        "-p",
                    ],
                    5,
                ),
                (
                    ["tmux", "send-keys", "-t", "%0", "Enter"],
                    5,
                )
            ],
        )

    def test_send_to_codex_tmux_accepts_submit_key_override(self):
        calls = []

        def fake_run(argv, *, timeout_seconds=5):
            calls.append(argv)
            return core.CommandResult(argv=argv, returncode=0, stdout="", stderr="")

        result = core.send_to_codex_tmux(
            "hello",
            target_tmux_pane="%0",
            submit_key="Enter",
            runner=fake_run,
        )

        self.assertTrue(result.ok)
        self.assertEqual(calls[-1], ["tmux", "send-keys", "-t", "%0", "Enter"])

    def test_send_to_codex_tmux_reports_buffer_stage_failure(self):
        def fake_run(argv, *, timeout_seconds=5):
            return core.CommandResult(argv=argv, returncode=1, stdout="", stderr="bad pane")

        result = core.send_to_codex_tmux(
            "hello",
            target_tmux_pane="%missing",
            submit_key="C-j",
            runner=fake_run,
        )

        self.assertFalse(result.ok)
        self.assertEqual(result.stage, "buffer")
        self.assertEqual(result.submit_key, "C-j")
        self.assertIn("buffer stage failed", result.message)
        self.assertIn("bad pane", result.message)

    def test_send_to_codex_tmux_reports_submit_stage_failure(self):
        calls = []

        def fake_run(argv, *, timeout_seconds=5):
            calls.append(argv)
            if len(calls) < 3:
                return core.CommandResult(argv=argv, returncode=0, stdout="", stderr="")
            return core.CommandResult(argv=argv, returncode=2, stdout="", stderr="bad key")

        result = core.send_to_codex_tmux(
            "hello",
            target_tmux_pane="%0",
            submit_key="C-m",
            runner=fake_run,
            sleeper=lambda seconds: None,
        )

        self.assertFalse(result.ok)
        self.assertEqual(result.stage, "submit")
        self.assertEqual(result.submit_key, "C-m")
        self.assertIn("submit stage failed", result.message)
        self.assertIn("bad key", result.message)

    def test_send_to_codex_tmux_rejects_invalid_submit_key(self):
        with self.assertRaisesRegex(core.ConfigError, "submit_key"):
            core.send_to_codex_tmux(
                "hello",
                target_tmux_pane="%0",
                submit_key="Space",
            )

    def test_bot_reports_send_failure_without_waiting_for_reply(self):
        class FakeAuthor:
            bot = False
            id = 123

        class FakeChannel:
            id = 456

            def __init__(self):
                self.sent = []

            async def send(self, text):
                self.sent.append(text)

        class FakeMessage:
            author = FakeAuthor()
            guild = None
            content = "hello"

            def __init__(self):
                self.channel = FakeChannel()

        config = core.BotConfig(
            discord_token="x",
            allowed_user_ids=[123],
            codex_bridge=core.CodexBridgeConfig(
                enabled=True,
                target_tmux_pane="%0",
                dm_plain_text_to_codex=True,
                submit_key="C-j",
            ),
        )
        client = bot.MobileAgentBot(config)
        failed = core.TmuxSendResult(
            ok=False,
            stage="submit",
            submit_key="C-j",
            message="tmux submit stage failed for key C-j: bad key",
        )
        pipe_ok = core.CommandResult(argv=["tmux", "pipe-pane"], returncode=0)

        async def run_test():
            message = FakeMessage()
            with patch.object(core, "ensure_codex_pipe_log", return_value=pipe_ok):
                with patch.object(core, "codex_pipe_log_offset", return_value=0):
                    with patch.object(core, "send_to_codex_tmux", return_value=failed):
                        with patch.object(bot, "wait_for_codex_stream_reply") as wait_mock:
                            await client.on_message(message)

            wait_mock.assert_not_called()
            self.assertEqual(message.channel.sent, ["Codex bridge send failed: tmux submit stage failed for key C-j: bad key"])

        import asyncio

        asyncio.run(run_test())

    def test_bot_reports_pipe_setup_failure_without_sending_to_codex(self):
        class FakeAuthor:
            bot = False
            id = 123

        class FakeChannel:
            id = 456

            def __init__(self):
                self.sent = []

            async def send(self, text):
                self.sent.append(text)

        class FakeMessage:
            author = FakeAuthor()
            guild = None
            content = "hello"

            def __init__(self):
                self.channel = FakeChannel()

        config = core.BotConfig(
            discord_token="x",
            allowed_user_ids=[123],
            codex_bridge=core.CodexBridgeConfig(
                enabled=True,
                target_tmux_pane="%0",
                dm_plain_text_to_codex=True,
                submit_key="C-j",
            ),
        )
        client = bot.MobileAgentBot(config)
        pipe_failed = core.CommandResult(argv=["tmux", "pipe-pane"], returncode=1, stderr="bad pane")

        async def run_test():
            message = FakeMessage()
            with patch.object(core, "ensure_codex_pipe_log", return_value=pipe_failed):
                with patch.object(core, "send_to_codex_tmux") as send_mock:
                    with patch.object(bot, "wait_for_codex_stream_reply") as wait_mock:
                        await client.on_message(message)

            send_mock.assert_not_called()
            wait_mock.assert_not_called()
            self.assertEqual(message.channel.sent, ["Codex bridge pipe setup failed: bad pane"])

        import asyncio

        asyncio.run(run_test())

    def test_bot_dm_success_uses_typing_without_intermediate_ack(self):
        class FakeAuthor:
            bot = False
            id = 123

        class FakeTyping:
            def __init__(self, channel):
                self.channel = channel

            async def __aenter__(self):
                self.channel.typing_entries += 1

            async def __aexit__(self, exc_type, exc, traceback):
                self.channel.typing_exits += 1

        class FakeChannel:
            id = 456

            def __init__(self):
                self.sent = []
                self.typing_entries = 0
                self.typing_exits = 0

            async def send(self, text):
                self.sent.append(text)

            def typing(self):
                return FakeTyping(self)

        class FakeMessage:
            author = FakeAuthor()
            guild = None
            content = "请只回复 AUTOSUBMIT_OK_20260509"

            def __init__(self):
                self.channel = FakeChannel()

        config = core.BotConfig(
            discord_token="x",
            allowed_user_ids=[123],
            codex_bridge=core.CodexBridgeConfig(
                enabled=True,
                target_tmux_pane="%0",
                dm_plain_text_to_codex=True,
                submit_key="Enter",
            ),
        )
        client = bot.MobileAgentBot(config)
        sent = core.TmuxSendResult(
            ok=True,
            stage="complete",
            submit_key="Enter",
            message="ok",
        )
        pipe_ok = core.CommandResult(argv=["tmux", "pipe-pane"], returncode=0)

        async def run_test():
            message = FakeMessage()
            with patch.object(core, "ensure_codex_pipe_log", return_value=pipe_ok):
                with patch.object(core, "codex_pipe_log_offset", return_value=123):
                    with patch.object(core, "send_to_codex_tmux", return_value=sent):
                        with patch.object(bot, "wait_for_codex_stream_reply", return_value="AUTOSUBMIT_OK_20260509") as wait_mock:
                            await client.on_message(message)

            self.assertEqual(message.channel.sent, ["AUTOSUBMIT_OK_20260509"])
            self.assertEqual(message.channel.typing_entries, 1)
            self.assertEqual(message.channel.typing_exits, 1)
            wait_mock.assert_called_once()
            self.assertEqual(wait_mock.call_args.kwargs["offset"], 123)

        import asyncio

        asyncio.run(run_test())

    def test_capture_tmux_pane_uses_fixed_argv_and_clamps_lines(self):
        calls = []

        def fake_run(argv, *, timeout_seconds=5):
            calls.append((argv, timeout_seconds))
            return "screen"

        result = core.capture_tmux_pane(
            target_tmux_pane="%0",
            lines=999,
            runner=fake_run,
        )

        self.assertEqual(result, "screen")
        self.assertEqual(
            calls,
            [
                (
                    ["tmux", "capture-pane", "-p", "-t", "%0", "-S", "-120"],
                    5,
                )
            ],
        )

    def test_reply_capture_extracts_new_output_from_baseline_overlap(self):
        baseline = "old line\nprompt >"
        current = "old line\nprompt >\nCodex answer\nsecond line"

        reply = core.format_codex_reply_capture(baseline, current, limit=200)

        self.assertEqual(reply, "Codex answer\nsecond line")

    def test_reply_capture_extracts_codex_reply_when_baseline_anchor_is_mid_screen(self):
        baseline = "\n".join(
            [
                "older context",
                "stable anchor line 1",
                "stable anchor line 2",
                "stable anchor line 3",
            ]
        )
        current = "\n".join(
            [
                "scrolled-away replacement",
                "stable anchor line 1",
                "stable anchor line 2",
                "stable anchor line 3",
                "",
                "› 请只回复 AUTOSUBMIT_OK_20260509",
                "",
                "• AUTOSUBMIT_OK_20260509",
                "",
                "› ",
            ]
        )

        reply = core.format_codex_reply_capture(
            baseline,
            current,
            sent_text="请只回复 AUTOSUBMIT_OK_20260509",
            limit=200,
        )

        self.assertEqual(reply, "AUTOSUBMIT_OK_20260509")

    def test_reply_capture_anchors_before_mutable_prompt_and_returns_uppercase_marker(self):
        baseline = "\n".join(
            [
                "previous assistant output",
                "stable anchor line 1",
                "stable anchor line 2",
                "",
                "› ",
            ]
        )
        current = "\n".join(
            [
                "previous assistant output",
                "stable anchor line 1",
                "stable anchor line 2",
                "",
                "› DISCORD_E2E_OK_20260510",
                "",
                "• DISCORD_E2E_OK_20260510",
                "",
                "› ",
            ]
        )

        reply = core.format_codex_reply_capture(
            baseline,
            current,
            sent_text="DISCORD_E2E_OK_20260510",
            limit=200,
        )

        self.assertEqual(reply, "DISCORD_E2E_OK_20260510")

    def test_reply_capture_does_not_return_baseline_history_when_diff_unreliable(self):
        baseline = "unrelated old screen"
        current = "\n".join(f"line {number}" for number in range(100))

        reply = core.format_codex_reply_capture(baseline, current, limit=2000)

        self.assertEqual(reply, "")

    def test_reply_capture_filters_injected_user_text(self):
        baseline = "old line\nprompt >"
        current = "old line\nprompt >\ncheck status\nCodex answer"

        reply = core.format_codex_reply_capture(
            baseline,
            current,
            sent_text="check status",
            limit=200,
        )

        self.assertEqual(reply, "Codex answer")

    def test_timeout_reply_does_not_include_historical_capture(self):
        reply = core.format_codex_reply_timeout("old assistant answer\nprompt >", limit=2000)

        self.assertIn("Timed out waiting for new Codex output", reply)
        self.assertIn("/screen", reply)
        self.assertNotIn("old assistant answer", reply)

    def test_reply_capture_truncates_for_discord(self):
        baseline = "prompt"
        current = "prompt\n" + ("x" * 200)

        reply = core.format_codex_reply_capture(baseline, current, limit=30)

        self.assertEqual(len(reply), 30)
        self.assertTrue(reply.endswith("..."))

    def test_strip_ansi_control_sequences_keeps_reply_text(self):
        raw = "\x1b[2K\r\x1b[32m• DISCORD_E2E_OK_20260510_STREAM\x1b[0m\x07"

        cleaned = core.strip_ansi_control_sequences(raw)

        self.assertEqual(cleaned.strip(), "• DISCORD_E2E_OK_20260510_STREAM")

    def test_stream_log_reads_only_bytes_after_offset(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "codex-pane.log"
            path.write_text("old history\n", encoding="utf-8")
            offset = path.stat().st_size
            path.write_text("old history\nnew reply\n", encoding="utf-8")

            self.assertEqual(core.read_codex_pipe_log_since(path, offset), "new reply\n")

    def test_stream_log_default_cap_includes_long_redraw_and_marker(self):
        marker = "DISCORD_E2E_OK_20260510_STREAM2"
        sent_text = f"请 只 回 复  {marker}"
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "codex-pane.log"
            path.write_text("old history\n", encoding="utf-8")
            offset = path.stat().st_size
            noisy_redraw = ("•Working(0s • esc to interrupt)\n" * 500)
            path.write_text(
                "old history\n" + noisy_redraw + f"› {sent_text}\n\n• {marker}\n",
                encoding="utf-8",
            )

            stream = core.read_codex_pipe_log_since(path, offset)
            reply = core.format_codex_stream_reply(stream, sent_text=sent_text, limit=200)

            self.assertIn(marker, stream)
            self.assertEqual(reply, marker)

    def test_stream_log_cap_preserves_front_instead_of_tail(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "codex-pane.log"
            path.write_text("old history\n", encoding="utf-8")
            offset = path.stat().st_size
            path.write_text(
                "old history\n1. first point\n" + ("middle noise\n" * 20) + "6. sixth point\n",
                encoding="utf-8",
            )

            stream = core.read_codex_pipe_log_since(path, offset, max_bytes=80)

            self.assertIn("1. first point", stream)
            self.assertNotIn("6. sixth point", stream)
            self.assertIn("truncated", stream)

    def test_stream_reply_extracts_marker_and_filters_sent_text(self):
        stream = "\x1b[?25l› DISCORD_E2E_OK_20260510_STREAM\n\n• DISCORD_E2E_OK_20260510_STREAM\n\n› "

        reply = core.format_codex_stream_reply(
            stream,
            sent_text="DISCORD_E2E_OK_20260510_STREAM",
            limit=200,
        )

        self.assertEqual(reply, "DISCORD_E2E_OK_20260510_STREAM")

    def test_stream_reply_preserves_long_numbered_reply_front_and_back(self):
        stream = "\n".join(
            [
                "› 总结下当前的状态和后续要继续做的工作",
                "",
                "• 当前状态",
                "1. Reliable Auto-Submit 已完成",
                "2. Typing 已完成",
                "3. Reply Capture 已完成",
                "4. Startup Automation 待做",
                "5. Codex Slash Commands 待做",
                "6. 运行与安全加固",
                "   - token rotate",
                "   - launchd/systemd 化",
                "",
                "› ",
            ]
        )

        reply = core.format_codex_stream_reply(
            stream,
            sent_text="总结下当前的状态和后续要继续做的工作",
            limit=2000,
        )

        self.assertIn("1. Reliable Auto-Submit 已完成", reply)
        self.assertIn("6. 运行与安全加固", reply)
        self.assertNotIn("›", reply)

    def test_stream_reply_extracts_marker_with_orphan_ansi_prefix(self):
        marker = "DISCORD_E2E_OK_20260510_STREAM2"
        sent_text = f"请 只 回 复  {marker}"
        stream = f"39;49m› {sent_text}\n\n39;49m• {marker}\n"

        reply = core.format_codex_stream_reply(
            stream,
            sent_text=sent_text,
            limit=200,
        )

        self.assertEqual(reply, marker)

    def test_strip_ansi_control_sequences_removes_orphan_csi_fragments(self):
        raw = "13;3H- 把选择传回 Codex\n;49m6. 运行与安全加固\n[52;Working"

        cleaned = core.strip_ansi_control_sequences(raw)

        self.assertNotIn("13;3H", cleaned)
        self.assertNotIn(";49m", cleaned)
        self.assertNotIn("[52;", cleaned)
        self.assertIn("- 把选择传回 Codex", cleaned)
        self.assertIn("6. 运行与安全加固", cleaned)

    def test_discord_message_chunks_preserve_beginning_and_end(self):
        text = "\n".join(
            [
                "1. first point " + ("a" * 80),
                "2. second point " + ("b" * 80),
                "3. third point " + ("c" * 80),
                "4. fourth point " + ("d" * 80),
                "5. fifth point " + ("e" * 80),
                "6. sixth point " + ("f" * 80),
            ]
        )

        chunks = core.split_for_discord(text, limit=120)

        self.assertGreater(len(chunks), 1)
        self.assertTrue(chunks[0].startswith("1. first point"))
        self.assertIn("6. sixth point", chunks[-1])
        self.assertEqual("".join(chunks), text)

    def test_stream_reply_does_not_treat_orphan_ansi_echo_as_reply(self):
        marker = "DISCORD_E2E_OK_20260510_STREAM2"
        sent_text = f"请 只 回 复  {marker}"
        stream = f"39;49m› {sent_text}\n\n› "

        reply = core.format_codex_stream_reply(
            stream,
            sent_text=sent_text,
            limit=200,
        )

        self.assertEqual(reply, "")

    def test_stream_reply_ignores_redrawn_history_before_sent_text(self):
        stream = "\n".join(
            [
                "old assistant answer redrawn by TUI",
                "› DISCORD_E2E_OK_20260510_STREAM2",
                "",
                "• DISCORD_E2E_OK_20260510_STREAM2",
                "",
                "› ",
            ]
        )

        reply = core.format_codex_stream_reply(
            stream,
            sent_text="DISCORD_E2E_OK_20260510_STREAM2",
            limit=200,
        )

        self.assertEqual(reply, "DISCORD_E2E_OK_20260510_STREAM2")

    def test_stream_reply_prefers_assistant_prefix_after_working_status(self):
        stream = "\n".join(
            [
                "› DISCORD_E2E_OK_20260510_STREAM3",
                "thinking",
                "working",
                "• DISCORD_E2E_OK_20260510_STREAM3",
                "",
                "› ",
            ]
        )

        reply = core.format_codex_stream_reply(
            stream,
            sent_text="DISCORD_E2E_OK_20260510_STREAM3",
            limit=200,
        )

        self.assertEqual(reply, "DISCORD_E2E_OK_20260510_STREAM3")

    def test_stream_reply_rejects_tui_working_status_noise(self):
        stream = (
            "•Working(0s • esc to interrupt)"
            "›Explain this codebase"
            "gpt-5.5 high · ~ · Main [default]"
            "WWo•Wor•Work..."
        )

        reply = core.format_codex_stream_reply(
            stream,
            sent_text="DISCORD_E2E_OK_20260510_STREAM1",
            limit=200,
        )

        self.assertEqual(reply, "")

    def test_stream_reply_prefers_unique_marker_over_tui_status_noise(self):
        stream = "\n".join(
            [
                "•Working(0s • esc to interrupt)›Explain this codebase",
                "gpt-5.5 high · ~ · Main [default]",
                "WWo•Wor•Work...",
                "• DISCORD_E2E_OK_20260510_STREAM1",
                "› Explain this codebase",
            ]
        )

        reply = core.format_codex_stream_reply(
            stream,
            sent_text="DISCORD_E2E_OK_20260510_STREAM1",
            limit=200,
        )

        self.assertEqual(reply, "DISCORD_E2E_OK_20260510_STREAM1")

    def test_stream_timeout_does_not_read_history_before_offset(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "codex-pane.log"
            path.write_text("old assistant answer\n", encoding="utf-8")
            offset = path.stat().st_size

            stream = core.read_codex_pipe_log_since(path, offset)
            reply = core.format_codex_stream_reply(stream, sent_text="new request", limit=200)
            timeout = core.format_codex_reply_timeout("old assistant answer", limit=200)

            self.assertEqual(reply, "")
            self.assertNotIn("old assistant answer", timeout)

    def test_ensure_codex_pipe_log_uses_fixed_tmux_argv_without_sent_text(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "codex-pane.log"

            def fake_run(argv, *, timeout_seconds=5):
                calls.append((argv, timeout_seconds))
                return core.CommandResult(argv=argv, returncode=0, stdout="", stderr="")

            result = core.ensure_codex_pipe_log(
                target_tmux_pane="%0",
                log_path=path,
                runner=fake_run,
            )

        self.assertTrue(result.ok)
        self.assertEqual(calls[0][0][:4], ["tmux", "pipe-pane", "-t", "%0"])
        self.assertEqual(calls[0][1], 5)
        self.assertIn("cat >>", calls[0][0][4])
        self.assertIn("codex-pane.log", calls[0][0][4])
        self.assertNotIn("DISCORD_E2E", " ".join(calls[0][0]))


if __name__ == "__main__":
    unittest.main()
