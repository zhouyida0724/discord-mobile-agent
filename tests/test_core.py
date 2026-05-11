import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_truncate_for_discord_adds_marker(self):
        text = "a" * 20

        self.assertEqual(core.truncate_for_discord(text, limit=10), "aaaaaaa...")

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

    def test_run_fixed_command_does_not_use_shell(self):
        result = core.run_fixed_command(["/bin/echo", "hello"], timeout_seconds=2)

        self.assertEqual(result, "hello")

    def test_status_summary_does_not_reference_terminal_fallback(self):
        config = core.BotConfig(discord_token="x", allowed_user_ids=[123])

        with patch.object(core, "tailscale_summary", return_value="tailscale unavailable"):
            reply = core.status_summary(config)

        self.assertIn("host:", reply)
        self.assertIn("tailscale:", reply)
        self.assertNotIn("terminal fallback", reply.lower())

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

    def test_load_config_ignores_legacy_terminal_bridge_without_exposing_bridge_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "discord_token": "x",
                        "allowed_user_ids": [123],
                        "codex" + "_bridge": {
                            "enabled": True,
                            "target_" + "t" + "mux_pane": "%0",
                            "dm_plain_text" + "_to_codex": True,
                            "submit" + "_key": "Space",
                        },
                    }
                ),
                encoding="utf-8",
            )

            config = core.load_config(path)

            self.assertFalse(hasattr(config, "codex" + "_bridge"))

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


if __name__ == "__main__":
    unittest.main()
