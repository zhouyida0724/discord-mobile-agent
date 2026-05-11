from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import discord

from . import commands
from . import core


def is_view_owner(*, owner_id: int, interaction_user_id: int) -> bool:
    return int(owner_id) == int(interaction_user_id)


def model_menu_text(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    current_model = commands.active_model_label(bot_config, user_id=user_id, channel_id=channel_id)
    current_reasoning = commands.active_reasoning_label(bot_config, user_id=user_id, channel_id=channel_id)
    return (
        "Select Codex worker model. Step 1 of 2.\n"
        f"Current settings: model: `{current_model}`, reasoning: `{current_reasoning}`"
    )


def mode_menu_text(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    current_mode = commands.active_mode(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)
    sandbox = commands.active_sandbox_label(bot_config, user_id=user_id, channel_id=channel_id)
    profile = commands.active_profile(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)
    return (
        "Select mobile worker mode preset.\n"
        f"Current mode: `{current_mode}`, profile: `{profile}`, sandbox: `{sandbox}`"
    )


def profile_menu_text(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    current_profile = commands.active_profile(bot_config.codex_commands, user_id=user_id, channel_id=channel_id)
    return f"Select bot-side worker profile.\nCurrent profile: `{current_profile}`"


def cancel_menu_text(*, run_id: str) -> str:
    return f"Confirm cancel for active Codex worker job `{run_id}`."


def new_session_menu_text() -> str:
    return "Start a new Discord worker session? Run history is kept."


def resume_menu_text() -> str:
    return "Select a Discord worker session to resume."


def permissions_menu_text(bot_config: core.BotConfig, *, user_id: int, channel_id: int) -> str:
    sandbox = commands.active_sandbox_label(bot_config, user_id=user_id, channel_id=channel_id)
    return f"Select worker sandbox. approval_policy remains `never`.\nCurrent sandbox: `{sandbox}`"


def projects_menu_text(bot_config: core.BotConfig) -> str:
    return "Select active worker cwd. Only configured project roots are available; session id will be reset."


def init_menu_text(*, target_path) -> str:
    action = "update" if target_path.exists() else "create"
    if _is_home_agents_path(target_path):
        return f"Generate draft only for protected home-level AGENTS.md `{target_path}`? No file will be overwritten."
    return f"Generate draft only to {action} `{target_path}`? No file will be overwritten."


class OwnedComponentView(discord.ui.View):
    def __init__(
        self,
        bot_config: core.BotConfig,
        *,
        owner_user_id: int,
        channel_id: int,
        timeout_content: str,
    ):
        super().__init__(timeout=bot_config.codex_commands.pending_timeout_seconds)
        self.bot_config = bot_config
        self.owner_user_id = int(owner_user_id)
        self.channel_id = int(channel_id)
        self.timeout_content = timeout_content
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if is_view_owner(owner_id=self.owner_user_id, interaction_user_id=interaction.user.id):
            return True
        await interaction.response.send_message("This menu belongs to another user.", ephemeral=True)
        return False

    def disable_components(self) -> None:
        for child in self.children:
            child.disabled = True

    async def on_timeout(self) -> None:
        self.disable_components()
        if self.message is not None:
            await self.message.edit(content=self.timeout_content, view=self)


class FlowSelect(discord.ui.Select):
    def __init__(self, *, step: str, placeholder: str, values: list[str], custom_id: str):
        options = [
            discord.SelectOption(
                label=value,
                value=value,
                description=_option_description(step=step, value=value),
            )
            for value in values
        ]
        super().__init__(
            placeholder=placeholder,
            min_values=1,
            max_values=1,
            options=options,
            custom_id=custom_id,
        )
        self.step = step

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, OwnedComponentView) or not hasattr(view, "handle_select"):
            await interaction.response.send_message("Menu is unavailable.", ephemeral=True)
            return
        await view.handle_select(interaction, step=self.step, value=self.values[0])


class ProjectSelect(discord.ui.Select):
    def __init__(self, *, projects: list[str]):
        options = []
        for project in projects:
            path = Path(project)
            label = path.name or str(path)
            options.append(
                discord.SelectOption(
                    label=label[:100],
                    value=str(path),
                    description=_truncate_option_description(str(path)),
                )
            )
        super().__init__(
            placeholder="Choose worker cwd",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="discord_mobile_agent:projects",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, OwnedComponentView) or not hasattr(view, "handle_select"):
            await interaction.response.send_message("Project menu is unavailable.", ephemeral=True)
            return
        await view.handle_select(interaction, step="project", value=self.values[0])


class ModelSelectView(OwnedComponentView):
    def __init__(self, bot_config: core.BotConfig, *, owner_user_id: int, channel_id: int):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="Model selector expired.",
        )
        self.selected_model = commands.DEFAULT_MODEL
        self.show_model_step()

    def show_model_step(self) -> None:
        self.clear_items()
        self.add_item(
            FlowSelect(
                step="model",
                placeholder="Choose worker model",
                values=self.bot_config.codex_commands.model_options,
                custom_id="discord_mobile_agent:model:model",
            )
        )

    def show_reasoning_step(self) -> None:
        self.clear_items()
        self.add_item(
            FlowSelect(
                step="reasoning",
                placeholder="Choose reasoning effort",
                values=self.bot_config.codex_commands.reasoning_options,
                custom_id="discord_mobile_agent:model:reasoning",
            )
        )

    def apply_model_choice(self, model: str) -> str:
        self.selected_model = str(model).strip() or commands.DEFAULT_MODEL
        self.show_reasoning_step()
        return f"Select reasoning effort. Step 2 of 2.\nSelected model: `{self.selected_model}`"

    def apply_reasoning_choice(self, reasoning: str) -> str:
        selected_reasoning = str(reasoning).strip() or commands.DEFAULT_REASONING
        commands.write_active_worker_settings(
            self.bot_config.codex_commands,
            user_id=self.owner_user_id,
            channel_id=self.channel_id,
            model=self.selected_model,
            reasoning=selected_reasoning,
        )
        self.disable_components()
        self.stop()
        return f"Active Codex worker settings: model: {self.selected_model}, reasoning: {selected_reasoning}"

    async def handle_select(self, interaction: discord.Interaction, *, step: str, value: str) -> None:
        if step == "model":
            content = self.apply_model_choice(value)
        elif step == "reasoning":
            content = self.apply_reasoning_choice(value)
        else:
            content = "Unknown menu step."
            self.disable_components()
        await interaction.response.edit_message(content=content, view=self)


class ModeSelectView(OwnedComponentView):
    def __init__(self, bot_config: core.BotConfig, *, owner_user_id: int, channel_id: int):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="Mode selector expired.",
        )
        self.add_item(
            FlowSelect(
                step="mode",
                placeholder="Choose worker mode",
                values=list(commands.MODE_PRESETS.keys()),
                custom_id="discord_mobile_agent:mode",
            )
        )

    def apply_mode_choice(self, mode: str) -> str:
        selected = str(mode).strip().lower()
        commands.write_active_mode(
            self.bot_config.codex_commands,
            user_id=self.owner_user_id,
            channel_id=self.channel_id,
            mode=selected,
        )
        sandbox = commands.active_sandbox(self.bot_config.codex_commands, user_id=self.owner_user_id, channel_id=self.channel_id)
        profile = commands.active_profile(self.bot_config.codex_commands, user_id=self.owner_user_id, channel_id=self.channel_id)
        self.disable_components()
        self.stop()
        return f"Active worker mode: {selected}; profile: {profile}; sandbox: {sandbox}"

    async def handle_select(self, interaction: discord.Interaction, *, step: str, value: str) -> None:
        if step != "mode":
            content = "Unknown menu step."
            self.disable_components()
        else:
            content = self.apply_mode_choice(value)
        await interaction.response.edit_message(content=content, view=self)


class ProfileSelectView(OwnedComponentView):
    def __init__(self, bot_config: core.BotConfig, *, owner_user_id: int, channel_id: int):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="Profile selector expired.",
        )
        self.add_item(
            FlowSelect(
                step="profile",
                placeholder="Choose worker profile",
                values=[profile for profile, _label in commands.PROFILE_CHOICES],
                custom_id="discord_mobile_agent:profile",
            )
        )

    def apply_profile_choice(self, profile: str) -> str:
        selected_profile = str(profile).strip() or "default"
        commands.write_active_profile(
            self.bot_config.codex_commands,
            user_id=self.owner_user_id,
            channel_id=self.channel_id,
            profile=selected_profile,
        )
        self.disable_components()
        self.stop()
        return f"Active worker profile: {selected_profile}"

    def apply_agent_choice(self, profile: str) -> str:
        return self.apply_profile_choice(profile)

    async def handle_select(self, interaction: discord.Interaction, *, step: str, value: str) -> None:
        if step not in {"profile", "agent"}:
            content = "Unknown menu step."
            self.disable_components()
        else:
            content = self.apply_profile_choice(value)
        await interaction.response.edit_message(content=content, view=self)


class CancelButton(discord.ui.Button):
    def __init__(self, *, action: str, label: str, style: discord.ButtonStyle):
        super().__init__(label=label, style=style, custom_id=f"discord_mobile_agent:cancel:{action}")
        self.action = action

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, CancelJobView):
            await interaction.response.send_message("Cancel menu is unavailable.", ephemeral=True)
            return
        if self.action == "confirm":
            content = view.apply_cancel_confirm()
        else:
            content = view.apply_keep_running()
        await interaction.response.edit_message(content=content, view=view)


class CancelJobView(OwnedComponentView):
    def __init__(
        self,
        bot_config: core.BotConfig,
        *,
        owner_user_id: int,
        channel_id: int,
        run_id: str,
        cancel_callback: Callable[[], bool],
    ):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content=f"Cancel confirmation expired for `{run_id}`.",
        )
        self.run_id = run_id
        self.cancel_callback = cancel_callback
        self.add_item(CancelButton(action="confirm", label="Confirm cancel", style=discord.ButtonStyle.danger))
        self.add_item(CancelButton(action="keep", label="Keep running", style=discord.ButtonStyle.secondary))

    def apply_cancel_confirm(self) -> str:
        canceled = self.cancel_callback()
        self.disable_components()
        self.stop()
        if canceled:
            return f"Cancel requested for active Codex worker job `{self.run_id}`."
        return f"No active worker job found for `{self.run_id}`."

    def apply_keep_running(self) -> str:
        self.disable_components()
        self.stop()
        return f"Still running Codex worker job `{self.run_id}`."


class ConfirmButton(discord.ui.Button):
    def __init__(self, *, action: str, label: str, style: discord.ButtonStyle):
        super().__init__(label=label, style=style, custom_id=f"discord_mobile_agent:confirm:{action}")
        self.action = action

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, OwnedComponentView) or not hasattr(view, "handle_button"):
            await interaction.response.send_message("Button menu is unavailable.", ephemeral=True)
            return
        content, next_view = view.handle_button(self.action)
        await interaction.response.edit_message(content=content, view=next_view)


class NewSessionView(OwnedComponentView):
    def __init__(self, bot_config: core.BotConfig, *, owner_user_id: int, channel_id: int, reset_callback: Callable[[], bool]):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="New session confirmation expired.",
        )
        self.reset_callback = reset_callback
        self.add_item(ConfirmButton(action="confirm_new", label="Confirm new session", style=discord.ButtonStyle.danger))
        self.add_item(ConfirmButton(action="keep", label="Keep current", style=discord.ButtonStyle.secondary))

    def apply_confirm_new(self) -> str:
        self.reset_callback()
        self.disable_components()
        self.stop()
        return "New Discord worker session started. Previous run history was kept."

    def apply_keep_current(self) -> str:
        self.disable_components()
        self.stop()
        return "Keeping current Discord worker session."

    def handle_button(self, action: str):
        if action == "confirm_new":
            return self.apply_confirm_new(), self
        return self.apply_keep_current(), self


class ResumeSessionView(OwnedComponentView):
    def __init__(self, bot_config: core.BotConfig, *, owner_user_id: int, channel_id: int, candidates: list[str]):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="Resume session selector expired.",
        )
        self.add_item(
            FlowSelect(
                step="resume",
                placeholder="Choose session id",
                values=candidates[:25],
                custom_id="discord_mobile_agent:resume",
            )
        )

    def apply_resume_choice(self, session_id: str) -> str:
        selected = str(session_id).strip()
        commands.write_worker_session(self.bot_config, selected)
        self.disable_components()
        self.stop()
        return f"Resumed Discord worker session: {selected}"

    async def handle_select(self, interaction: discord.Interaction, *, step: str, value: str) -> None:
        content = self.apply_resume_choice(value) if step == "resume" else "Unknown menu step."
        await interaction.response.edit_message(content=content, view=self)


class PermissionsView(OwnedComponentView):
    def __init__(self, bot_config: core.BotConfig, *, owner_user_id: int, channel_id: int):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="Permissions selector expired.",
        )
        self.add_item(
            FlowSelect(
                step="sandbox",
                placeholder="Choose worker sandbox",
                values=["workspace-write", "read-only"],
                custom_id="discord_mobile_agent:permissions:sandbox",
            )
        )

    def apply_sandbox_choice(self, sandbox: str) -> str:
        commands.write_active_sandbox(
            self.bot_config.codex_commands,
            user_id=self.owner_user_id,
            channel_id=self.channel_id,
            sandbox=sandbox,
        )
        self.disable_components()
        self.stop()
        return f"Worker permissions updated: active sandbox: {sandbox}; approval_policy: never"

    async def handle_select(self, interaction: discord.Interaction, *, step: str, value: str) -> None:
        content = self.apply_sandbox_choice(value) if step == "sandbox" else "Unknown menu step."
        await interaction.response.edit_message(content=content, view=self)


class ProjectsSelectView(OwnedComponentView):
    def __init__(self, bot_config: core.BotConfig, *, owner_user_id: int, channel_id: int, projects: list[str]):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="Project selector expired.",
        )
        self.projects = projects[:25]
        self.add_item(ProjectSelect(projects=self.projects))

    def apply_project_choice(self, cwd: str) -> str:
        commands.write_active_cwd(
            self.bot_config,
            user_id=self.owner_user_id,
            channel_id=self.channel_id,
            cwd=cwd,
        )
        commands.reset_worker_session(self.bot_config)
        self.disable_components()
        self.stop()
        return f"Active worker cwd updated: `{commands.active_cwd(self.bot_config, user_id=self.owner_user_id, channel_id=self.channel_id)}`; session reset."

    async def handle_select(self, interaction: discord.Interaction, *, step: str, value: str) -> None:
        if step != "project":
            content = "Unknown menu step."
            self.disable_components()
        else:
            content = self.apply_project_choice(value)
        await interaction.response.edit_message(content=content, view=self)


class InitGenerateView(OwnedComponentView):
    def __init__(
        self,
        bot_config: core.BotConfig,
        *,
        owner_user_id: int,
        channel_id: int,
        target_path,
        generate_callback: Callable[[], object],
    ):
        super().__init__(
            bot_config,
            owner_user_id=owner_user_id,
            channel_id=channel_id,
            timeout_content="AGENTS.md draft confirmation expired.",
        )
        self.target_path = target_path
        self.generate_callback = generate_callback
        self.add_item(ConfirmButton(action="generate_init", label="Generate draft only", style=discord.ButtonStyle.primary))
        self.add_item(ConfirmButton(action="cancel", label="Cancel", style=discord.ButtonStyle.secondary))

    def apply_generate(self) -> str:
        draft_path = self.generate_callback()
        self.generated_draft_path = draft_path
        self.disable_components()
        self.stop()
        notes = [f"Draft AGENTS.md generated: `{draft_path}`."]
        if _is_home_agents_path(self.target_path):
            notes.append("home-level AGENTS.md is protected; draft generated only; no file was overwritten.")
        elif self.target_path.exists():
            notes.append("existing AGENTS.md detected; draft generated only; no file was overwritten.")
        else:
            notes.append("Draft generated only; no file was overwritten.")
        notes.append(f"manual local review/apply required before changing `{self.target_path}`.")
        return "\n".join(notes)

    def apply_cancel(self) -> str:
        self.disable_components()
        self.stop()
        return "AGENTS.md init canceled."

    def handle_button(self, action: str):
        if action == "generate_init":
            content = self.apply_generate()
            return content, self
        return self.apply_cancel(), self


def _option_description(*, step: str, value: str) -> str:
    if value == commands.DEFAULT_MODEL or value == commands.DEFAULT_REASONING:
        return "Use configured default"
    if step == "reasoning":
        return f"Use {value} reasoning effort"
    if step == "sandbox":
        return f"Use {value} sandbox"
    return f"Use {value}"


def _is_home_agents_path(target_path) -> bool:
    try:
        return Path(target_path).expanduser().resolve(strict=False) == (Path.home() / "AGENTS.md").resolve(strict=False)
    except OSError:
        return False


def _truncate_option_description(value: str) -> str:
    if len(value) <= 100:
        return value
    return "..." + value[-97:]
