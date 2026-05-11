import tempfile
import unittest
from pathlib import Path

from discord_mobile_agent import core
from discord_mobile_agent import interactions


def _config(tmpdir: str) -> core.BotConfig:
    return core.BotConfig(
        discord_token="x",
        allowed_user_ids=[123],
        codex_commands=core.CodexCommandsConfig(
            pending_timeout_seconds=300,
            profile_state_path=str(Path(tmpdir) / "profiles.json"),
            model_options=["default", "gpt-5.5", "gpt-5.4"],
            reasoning_options=["default", "low", "medium", "high", "xhigh"],
        ),
    )


class FakeSentMessage:
    def __init__(self):
        self.edits = []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)


class InteractionViewTests(unittest.TestCase):
    def test_owner_check_helper(self):
        self.assertTrue(interactions.is_view_owner(owner_id=123, interaction_user_id=123))
        self.assertFalse(interactions.is_view_owner(owner_id=123, interaction_user_id=999))

    def test_model_select_view_uses_owned_component_base_and_builds_model_options(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)

            view = interactions.ModelSelectView(config, owner_user_id=123, channel_id=456)

            self.assertIsInstance(view, interactions.OwnedComponentView)
            select = view.children[0]
            self.assertEqual([option.value for option in select.options], ["default", "gpt-5.5", "gpt-5.4"])
            self.assertFalse(select.disabled)

            view.disable_components()

            self.assertTrue(select.disabled)

    def test_model_choice_replaces_select_with_reasoning_step(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            view = interactions.ModelSelectView(config, owner_user_id=123, channel_id=456)

            content = view.apply_model_choice("gpt-5.4")

            self.assertIn("Select reasoning effort", content)
            self.assertIn("model: `gpt-5.4`", content)
            select = view.children[0]
            self.assertEqual([option.value for option in select.options], ["default", "low", "medium", "high", "xhigh"])
            self.assertFalse(select.disabled)

    def test_reasoning_choice_writes_state_and_disables_with_final_summary(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            view = interactions.ModelSelectView(config, owner_user_id=123, channel_id=456)
            view.apply_model_choice("gpt-5.4")

            content = view.apply_reasoning_choice("high")

            self.assertIn("model: gpt-5.4, reasoning: high", content)
            self.assertTrue(view.children[0].disabled)
            self.assertEqual(interactions.commands.active_model(config.codex_commands, user_id=123, channel_id=456), "gpt-5.4")
            self.assertEqual(interactions.commands.active_reasoning(config.codex_commands, user_id=123, channel_id=456), "high")

    def test_profile_select_view_writes_profile_and_disables_with_final_summary(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            view = interactions.ProfileSelectView(config, owner_user_id=123, channel_id=456)

            select = view.children[0]
            self.assertEqual([option.value for option in select.options], ["research", "coding", "testing", "execution"])

            content = view.apply_agent_choice("testing")

            self.assertIn("Active worker profile: testing", content)
            self.assertTrue(view.children[0].disabled)
            self.assertEqual(interactions.commands.active_profile(config.codex_commands, user_id=123, channel_id=456), "testing")

    def test_cancel_job_view_confirm_and_keep_disable_with_summary(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            calls = []
            view = interactions.CancelJobView(
                config,
                owner_user_id=123,
                channel_id=456,
                run_id="run-active",
                cancel_callback=lambda: calls.append("cancel") or True,
            )

            confirm = view.apply_cancel_confirm()
            self.assertIn("Cancel requested", confirm)
            self.assertEqual(calls, ["cancel"])
            self.assertTrue(all(child.disabled for child in view.children))

            keep_view = interactions.CancelJobView(
                config,
                owner_user_id=123,
                channel_id=456,
                run_id="run-active",
                cancel_callback=lambda: calls.append("unexpected") or True,
            )
            keep = keep_view.apply_keep_running()
            self.assertIn("Still running", keep)
            self.assertTrue(all(child.disabled for child in keep_view.children))

    def test_new_resume_permissions_and_init_views_use_shared_framework(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            calls = []

            new_view = interactions.NewSessionView(
                config,
                owner_user_id=123,
                channel_id=456,
                reset_callback=lambda: calls.append("new") or True,
            )
            self.assertIsInstance(new_view, interactions.OwnedComponentView)
            self.assertIn("New Discord worker session started", new_view.apply_confirm_new())
            self.assertTrue(all(child.disabled for child in new_view.children))

            resume_view = interactions.ResumeSessionView(config, owner_user_id=123, channel_id=456, candidates=["s1", "s2"])
            self.assertEqual([option.value for option in resume_view.children[0].options], ["s1", "s2"])
            self.assertIn("Resumed Discord worker session: s2", resume_view.apply_resume_choice("s2"))

            permissions_view = interactions.PermissionsView(config, owner_user_id=123, channel_id=456)
            self.assertEqual([option.value for option in permissions_view.children[0].options], ["workspace-write", "read-only"])
            self.assertIn("active sandbox: read-only", permissions_view.apply_sandbox_choice("read-only"))
            self.assertEqual(interactions.commands.active_sandbox(config.codex_commands, user_id=123, channel_id=456), "read-only")

            draft_path = Path(tmpdir) / "var" / "init-drafts" / "draft-1" / "AGENTS.md"
            draft_path.parent.mkdir(parents=True, exist_ok=True)
            draft_path.write_text("draft", encoding="utf-8")
            init_view = interactions.InitGenerateView(
                config,
                owner_user_id=123,
                channel_id=456,
                target_path=Path(tmpdir) / "cwd" / "AGENTS.md",
                generate_callback=lambda: draft_path,
            )
            content, next_view = init_view.handle_button("generate_init")
            self.assertIn("Draft AGENTS.md generated", content)
            self.assertIn(str(draft_path), content)
            self.assertIn("manual local review/apply required", content)
            self.assertIs(next_view, init_view)
            self.assertFalse(any(getattr(child, "label", "") == "Apply draft" for child in init_view.children))
            self.assertFalse((Path(tmpdir) / "cwd" / "AGENTS.md").exists())
            self.assertTrue(all(child.disabled for child in init_view.children))

    def test_init_generate_existing_agents_is_draft_only_without_apply(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            cwd = Path(tmpdir) / "cwd"
            target_path = cwd / "AGENTS.md"
            target_path.parent.mkdir(parents=True)
            target_path.write_text("keep me", encoding="utf-8")
            draft_path = Path(tmpdir) / "var" / "init-drafts" / "draft-2" / "AGENTS.md"
            draft_path.parent.mkdir(parents=True)
            draft_path.write_text("draft", encoding="utf-8")
            view = interactions.InitGenerateView(
                config,
                owner_user_id=123,
                channel_id=456,
                target_path=target_path,
                generate_callback=lambda: draft_path,
            )

            content, next_view = view.handle_button("generate_init")

            self.assertIs(next_view, view)
            self.assertIn("existing AGENTS.md detected", content)
            self.assertIn("draft generated only; no file was overwritten", content)
            self.assertFalse(any(getattr(child, "label", "") == "Apply draft" for child in view.children))
            self.assertEqual(target_path.read_text(encoding="utf-8"), "keep me")

    def test_init_generate_home_agents_is_draft_only_without_apply(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            draft_path = Path(tmpdir) / "var" / "init-drafts" / "draft-3" / "AGENTS.md"
            draft_path.parent.mkdir(parents=True)
            draft_path.write_text("draft", encoding="utf-8")
            view = interactions.InitGenerateView(
                config,
                owner_user_id=123,
                channel_id=456,
                target_path=Path.home() / "AGENTS.md",
                generate_callback=lambda: draft_path,
            )

            content, next_view = view.handle_button("generate_init")

            self.assertIs(next_view, view)
            self.assertIn("home-level AGENTS.md is protected", content)
            self.assertIn("manual local review/apply required", content)
            self.assertFalse(any(getattr(child, "label", "") == "Apply draft" for child in view.children))

    def test_projects_select_view_writes_active_cwd_and_resets_session(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project = Path(tmpdir) / "project-a"
            project.mkdir()
            config = _config(tmpdir)
            config = core.BotConfig(
                discord_token=config.discord_token,
                allowed_user_ids=config.allowed_user_ids,
                codex_worker=core.CodexWorkerConfig(enabled=True, run_dir=str(Path(tmpdir) / "var" / "codex-runs")),
                codex_commands=core.CodexCommandsConfig(
                    profile_state_path=config.codex_commands.profile_state_path,
                    project_roots=[str(project)],
                ),
            )
            state_path = Path(config.codex_worker.run_dir).parent / "codex-worker-state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text('{"session_id":"old-session"}', encoding="utf-8")
            view = interactions.ProjectsSelectView(config, owner_user_id=123, channel_id=456, projects=[str(project)])

            content = view.apply_project_choice(str(project))

            self.assertIn(str(project), content)
            self.assertIn("session reset", content)
            self.assertEqual(interactions.commands.active_cwd(config, user_id=123, channel_id=456), str(project))
            self.assertFalse(state_path.exists())
            self.assertTrue(all(child.disabled for child in view.children))

    def test_mode_select_view_writes_mode_profile_and_sandbox(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            view = interactions.ModeSelectView(config, owner_user_id=123, channel_id=456)

            content = view.apply_mode_choice("auto")

            self.assertIn("Active worker mode: auto", content)
            self.assertIn("profile: execution", content)
            self.assertIn("sandbox: workspace-write", content)
            self.assertEqual(interactions.commands.active_mode(config.codex_commands, user_id=123, channel_id=456), "auto")
            self.assertEqual(interactions.commands.active_profile(config.codex_commands, user_id=123, channel_id=456), "execution")
            self.assertEqual(interactions.commands.active_sandbox(config.codex_commands, user_id=123, channel_id=456), "workspace-write")
            self.assertTrue(all(child.disabled for child in view.children))

    def test_timeout_disables_components_and_edits_original_message(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _config(tmpdir)
            view = interactions.ModelSelectView(config, owner_user_id=123, channel_id=456)
            message = FakeSentMessage()
            view.message = message

            import asyncio

            asyncio.run(view.on_timeout())

            self.assertTrue(view.children[0].disabled)
            self.assertIn("expired", message.edits[0]["content"])
            self.assertIs(message.edits[0]["view"], view)


if __name__ == "__main__":
    unittest.main()
