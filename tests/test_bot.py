import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from discord_mobile_agent import bot
from discord_mobile_agent import commands
from discord_mobile_agent import core
from discord_mobile_agent import interactions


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
        self.sent_views = []
        self.typing_entries = 0
        self.typing_exits = 0

    async def send(self, text, **kwargs):
        self.sent.append(text)
        self.sent_views.append(kwargs.get("view"))
        return FakeSentMessage()

    def typing(self):
        return FakeTyping(self)


class FakeMessage:
    author = FakeAuthor()
    guild = None

    def __init__(self, content="hello"):
        self.content = content
        self.channel = FakeChannel()


class FakeSentMessage:
    def __init__(self):
        self.edits = []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)


def _codex_commands_config(tmpdir: str) -> core.CodexCommandsConfig:
    base = Path(tmpdir) / "interactions"
    return core.CodexCommandsConfig(
        interaction_state_path=str(base / "pending_interactions.json"),
        profile_state_path=str(base / "worker_profile.json"),
        project_roots=[str(Path(tmpdir) / "project-a")],
    )


class BotWorkerTests(unittest.TestCase):
    def test_bang_command_is_handled_locally_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for ! commands")

            async def run_test():
                message = FakeMessage("!help")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertEqual(message.channel.typing_entries, 0)
                self.assertTrue(any("!status" in sent for sent in message.channel.sent))

            asyncio.run(run_test())

    def test_unknown_bang_command_returns_help_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for unknown ! commands")

            async def run_test():
                message = FakeMessage("!bogus")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertTrue(any("Unknown command" in sent for sent in message.channel.sent))
                self.assertTrue(any("!help" in sent for sent in message.channel.sent))

            asyncio.run(run_test())

    def test_profile_command_does_not_create_text_pending_interaction(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    self.text = text
                    return bot.codex_worker.CodexWorkerResult(
                        ok=True,
                        run_id="run-plain",
                        run_dir=Path("/tmp/run-plain"),
                        last_message="plain worker reply",
                    )

            async def run_test():
                first = FakeMessage("!profile")
                second = FakeMessage("1")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(first)
                await client.on_message(second)

                self.assertTrue(worker.called)
                self.assertEqual(worker.text, "1")
                self.assertEqual(second.channel.typing_entries, 1)
                self.assertEqual(second.channel.sent, ["plain worker reply"])

            asyncio.run(run_test())

    def test_model_command_sends_native_select_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for !model")

            async def run_test():
                message = FakeMessage("!model")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertEqual(message.channel.typing_entries, 0)
                self.assertTrue(any("Select Codex worker model" in sent for sent in message.channel.sent))
                self.assertIsInstance(message.channel.sent_views[0], interactions.ModelSelectView)

            asyncio.run(run_test())

    def test_mode_command_sends_native_select_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for !mode")

            async def run_test():
                message = FakeMessage("!mode")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertTrue(any("Select mobile worker mode preset" in sent for sent in message.channel.sent))
                self.assertIsInstance(message.channel.sent_views[0], interactions.ModeSelectView)

            asyncio.run(run_test())

    def test_profile_command_sends_native_select_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for !profile")

            async def run_test():
                message = FakeMessage("!profile")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertEqual(message.channel.typing_entries, 0)
                self.assertTrue(any("Select bot-side worker profile" in sent for sent in message.channel.sent))
                self.assertIsInstance(message.channel.sent_views[0], interactions.ProfileSelectView)

            asyncio.run(run_test())

    def test_agent_command_returns_deprecated_explanation_without_view_or_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for !agent")

            async def run_test():
                message = FakeMessage("!agent")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertTrue(any("does not control Codex TUI /agent" in sent for sent in message.channel.sent))
                self.assertTrue(all(view is None for view in message.channel.sent_views))

            asyncio.run(run_test())

    def test_read_only_commands_do_not_generate_views_or_call_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "runs")),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for read-only commands")

            async def run_test():
                for content in ("!help", "!status", "!worker", "!runs", "!config"):
                    message = FakeMessage(content)
                    worker = FakeWorker()
                    client.codex_worker = worker

                    await client.on_message(message)

                    self.assertFalse(worker.called)
                    self.assertEqual(message.channel.typing_entries, 0)
                    self.assertTrue(all(view is None for view in message.channel.sent_views))

            asyncio.run(run_test())

    def test_new_resume_permissions_and_init_send_native_views_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True, cwd=tmpdir, run_dir=str(Path(tmpdir) / "runs")),
                codex_commands=_codex_commands_config(tmpdir),
            )
            Path(config.codex_worker.run_dir).mkdir(parents=True)
            (Path(config.codex_worker.run_dir) / "run-1").mkdir()
            (Path(config.codex_worker.run_dir) / "run-1" / "status.json").write_text('{"session_id":"s1"}', encoding="utf-8")
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for native command views")

            async def run_test():
                expected = {
                    "!new": interactions.NewSessionView,
                    "!resume": interactions.ResumeSessionView,
                    "!permissions": interactions.PermissionsView,
                    "!init": interactions.InitGenerateView,
                }
                for content, view_type in expected.items():
                    message = FakeMessage(content)
                    worker = FakeWorker()
                    client.codex_worker = worker

                    await client.on_message(message)

                    self.assertFalse(worker.called)
                    self.assertIsInstance(message.channel.sent_views[0], view_type)

            asyncio.run(run_test())

    def test_resume_without_candidates_is_text_only(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True, cwd=tmpdir, run_dir=str(Path(tmpdir) / "runs")),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            async def run_test():
                message = FakeMessage("!resume")
                await client.on_message(message)
                self.assertTrue(any("No resumable Discord worker sessions" in sent for sent in message.channel.sent))
                self.assertTrue(all(view is None for view in message.channel.sent_views))

            asyncio.run(run_test())

    def test_review_rejects_when_active_job_exists(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)
            client.active_worker_jobs[(123, 456)] = bot.ActiveWorkerJob(run_id="run-active")

            async def run_test():
                message = FakeMessage("!review")
                await client.on_message(message)
                self.assertTrue(any("worker job is already active" in sent for sent in message.channel.sent))

            asyncio.run(run_test())

    def test_cancel_with_active_job_sends_confirmation_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)
            client.active_worker_jobs[(123, 456)] = bot.ActiveWorkerJob(run_id="run-active")

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for !cancel")

            async def run_test():
                message = FakeMessage("!cancel")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertTrue(any("Confirm cancel" in sent for sent in message.channel.sent))
                self.assertIsInstance(message.channel.sent_views[0], interactions.CancelJobView)

            asyncio.run(run_test())

    def test_cancel_without_active_job_is_text_only(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            async def run_test():
                message = FakeMessage("!cancel")

                await client.on_message(message)

                self.assertTrue(any("No active worker job" in sent for sent in message.channel.sent))
                self.assertTrue(all(view is None for view in message.channel.sent_views))
                self.assertEqual(message.channel.typing_entries, 0)

            asyncio.run(run_test())

    def test_double_slash_model_alias_still_sends_native_select_without_worker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for //model alias")

            async def run_test():
                message = FakeMessage("//model")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertTrue(any("Select Codex worker model" in sent for sent in message.channel.sent))
                self.assertIsInstance(message.channel.sent_views[0], interactions.ModelSelectView)

            asyncio.run(run_test())

    def test_dm_uses_codex_worker_with_active_overrides(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)
            commands.write_active_worker_settings(
                config.codex_commands,
                user_id=123,
                channel_id=456,
                model="gpt-5.4",
                reasoning="high",
            )
            commands.write_active_cwd(config, user_id=123, channel_id=456, cwd=str(project))

            class FakeWorker:
                def run(self, text, **kwargs):
                    self.text = text
                    self.model_override = kwargs.get("model_override")
                    self.reasoning_override = kwargs.get("reasoning_override")
                    self.cwd_override = kwargs.get("cwd_override")
                    return bot.codex_worker.CodexWorkerResult(
                        ok=True,
                        run_id="run-1",
                        run_dir=Path("/tmp/run-1"),
                        last_message="worker reply",
                    )

            async def run_test():
                message = FakeMessage("worker please")
                client.codex_worker = FakeWorker()

                await client.on_message(message)

                self.assertEqual(client.codex_worker.model_override, "gpt-5.4")
                self.assertEqual(client.codex_worker.reasoning_override, "high")
                self.assertEqual(client.codex_worker.cwd_override, str(project))
                self.assertEqual(message.channel.sent, ["worker reply"])
                self.assertEqual(message.channel.typing_entries, 1)
                self.assertEqual(message.channel.typing_exits, 1)

            asyncio.run(run_test())

    def test_dm_with_worker_disabled_returns_clear_error_without_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=False),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            async def run_test():
                message = FakeMessage("ordinary worker request")

                await client.on_message(message)

                self.assertEqual(message.channel.sent, ["Codex worker is disabled. Enable codex_worker.enabled in config."])
                self.assertEqual(message.channel.typing_entries, 0)

            asyncio.run(run_test())

    def test_projects_command_sends_native_select_without_worker_and_empty_projects_text(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "runs")),
                codex_commands=_codex_commands_config(tmpdir),
            )
            client = bot.MobileAgentBot(config)

            class FakeWorker:
                called = False

                def run(self, text, **kwargs):
                    self.called = True
                    raise AssertionError("worker should not be called for !projects")

            async def run_valid():
                message = FakeMessage("!projects")
                worker = FakeWorker()
                client.codex_worker = worker

                await client.on_message(message)

                self.assertFalse(worker.called)
                self.assertIsInstance(message.channel.sent_views[0], interactions.ProjectsSelectView)

            asyncio.run(run_valid())

            empty_config = core.BotConfig(
                discord_token="x",
                allowed_user_ids=[123],
                codex_worker=core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "empty-runs")),
                codex_commands=core.CodexCommandsConfig(
                    profile_state_path=str(Path(tmpdir) / "empty-profiles.json"),
                    project_roots=[str(Path(tmpdir) / "missing")],
                ),
            )
            empty_client = bot.MobileAgentBot(empty_config)

            async def run_empty():
                message = FakeMessage("!projects")
                worker = FakeWorker()
                empty_client.codex_worker = worker

                await empty_client.on_message(message)

                self.assertFalse(worker.called)
                self.assertTrue(any("No configured project directories are available" in sent for sent in message.channel.sent))
                self.assertTrue(all(view is None for view in message.channel.sent_views))

            asyncio.run(run_empty())

    def test_dm_worker_failure_returns_short_error_and_run_id(self):
        config = core.BotConfig(
            discord_token="x",
            allowed_user_ids=[123],
            codex_worker=core.CodexWorkerConfig(enabled=True),
        )
        client = bot.MobileAgentBot(config)

        class FakeWorker:
            def run(self, text, **kwargs):
                return bot.codex_worker.CodexWorkerResult(
                    ok=False,
                    run_id="run-err",
                    run_dir=Path("/tmp/run-err"),
                    error="codex worker run run-err exited with code 2: boom",
                )

        async def run_test():
            message = FakeMessage("fail")
            client.codex_worker = FakeWorker()
            await client.on_message(message)

            self.assertEqual(len(message.channel.sent), 1)
            self.assertIn("Codex worker failed", message.channel.sent[0])
            self.assertIn("run-err", message.channel.sent[0])
            self.assertEqual(message.channel.typing_entries, 1)
            self.assertEqual(message.channel.typing_exits, 1)

        asyncio.run(run_test())


if __name__ == "__main__":
    unittest.main()
