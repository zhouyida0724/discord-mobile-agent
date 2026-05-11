from __future__ import annotations

import asyncio
import logging
import platform
from dataclasses import dataclass
from pathlib import Path

import discord
from discord import app_commands

from . import commands
from . import core
from . import codex_worker
from . import interactions

LOGGER = logging.getLogger(__name__)


@dataclass
class ActiveWorkerJob:
    run_id: str
    cancel_requested: bool = False


class MobileAgentBot(discord.Client):
    def __init__(self, config: core.BotConfig):
        intents = discord.Intents.default()
        intents.message_content = True
        client_options = {"intents": intents}
        if config.proxy_url:
            client_options["proxy"] = config.proxy_url
        super().__init__(**client_options)
        self.config = config
        self.tree = app_commands.CommandTree(self)
        self.codex_worker = (
            codex_worker.CodexWorker(config.codex_worker)
            if config.codex_worker.enabled
            else None
        )
        self.active_worker_jobs: dict[tuple[int, int], ActiveWorkerJob] = {}

    async def setup_hook(self) -> None:
        register_commands(self)
        if not self.config.codex_worker.enabled:
            await self._ensure_codex_pipe_log()
        if self.config.guild_id:
            guild = discord.Object(id=self.config.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        await self.tree.sync()

    async def _ensure_codex_pipe_log(self) -> core.CommandResult | None:
        bridge = self.config.codex_bridge
        if not bridge.enabled:
            return None
        result = await asyncio.to_thread(
            core.ensure_codex_pipe_log,
            target_tmux_pane=bridge.target_tmux_pane,
        )
        if not result.ok:
            LOGGER.warning("failed to enable Codex pipe log: %s", result.output_text())
        return result

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if message.guild is not None:
            return
        if not message.content:
            return
        if not core.is_authorized(
            self.config,
            user_id=message.author.id,
            channel_id=message.channel.id,
            is_dm=True,
        ):
            return

        parsed_command = commands.parse_command(message.content, self.config.codex_commands)
        if parsed_command is not None and parsed_command.name == "model":
            view = interactions.ModelSelectView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
            )
            sent = await message.channel.send(
                interactions.model_menu_text(
                    self.config,
                    user_id=message.author.id,
                    channel_id=message.channel.id,
                ),
                view=view,
            )
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "mode":
            view = interactions.ModeSelectView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
            )
            sent = await message.channel.send(
                interactions.mode_menu_text(
                    self.config,
                    user_id=message.author.id,
                    channel_id=message.channel.id,
                ),
                view=view,
            )
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "profile":
            view = interactions.ProfileSelectView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
            )
            sent = await message.channel.send(
                interactions.profile_menu_text(
                    self.config,
                    user_id=message.author.id,
                    channel_id=message.channel.id,
                ),
                view=view,
            )
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "cancel":
            key = self._active_job_key(message.author.id, message.channel.id)
            active_job = self.active_worker_jobs.get(key)
            if active_job is not None:
                run_id = active_job.run_id
                current_run_id = getattr(self.codex_worker, "current_run_id", None)
                if callable(current_run_id):
                    run_id = current_run_id() or run_id
                view = interactions.CancelJobView(
                    self.config,
                    owner_user_id=message.author.id,
                    channel_id=message.channel.id,
                    run_id=run_id,
                    cancel_callback=lambda: self._cancel_active_job(key),
                )
                sent = await message.channel.send(
                    interactions.cancel_menu_text(run_id=run_id),
                    view=view,
                )
                view.message = sent
                return
        if parsed_command is not None and parsed_command.name == "new":
            view = interactions.NewSessionView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
                reset_callback=lambda: commands.reset_worker_session(self.config),
            )
            sent = await message.channel.send(interactions.new_session_menu_text(), view=view)
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "resume":
            candidates = commands.resume_session_candidates(self.config)
            if not candidates:
                await message.channel.send("No resumable Discord worker sessions found.")
                return
            view = interactions.ResumeSessionView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
                candidates=candidates,
            )
            sent = await message.channel.send(interactions.resume_menu_text(), view=view)
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "permissions":
            view = interactions.PermissionsView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
            )
            sent = await message.channel.send(
                interactions.permissions_menu_text(
                    self.config,
                    user_id=message.author.id,
                    channel_id=message.channel.id,
                ),
                view=view,
            )
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "projects":
            projects = commands.valid_project_roots(self.config)
            if not projects:
                await message.channel.send("No configured project directories are available. Check codex_commands.project_roots.")
                return
            view = interactions.ProjectsSelectView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
                projects=projects,
            )
            sent = await message.channel.send(interactions.projects_menu_text(self.config), view=view)
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "init":
            target_path = Path(self.config.codex_worker.cwd) / "AGENTS.md"
            view = interactions.InitGenerateView(
                self.config,
                owner_user_id=message.author.id,
                channel_id=message.channel.id,
                target_path=target_path,
                generate_callback=lambda: commands.generate_init_draft(self.config),
            )
            sent = await message.channel.send(interactions.init_menu_text(target_path=target_path), view=view)
            view.message = sent
            return
        if parsed_command is not None and parsed_command.name == "review":
            key = self._active_job_key(message.author.id, message.channel.id)
            if key in self.active_worker_jobs:
                await message.channel.send("A worker job is already active; wait for it to finish before running !review.")
                return
            text = await asyncio.to_thread(
                commands.review_text,
                self.config,
                user_id=message.author.id,
                channel_id=message.channel.id,
            )
            for chunk in core.split_for_discord(text):
                await message.channel.send(chunk)
            return
        if parsed_command is not None and parsed_command.name == "diff":
            text = await asyncio.to_thread(
                commands.diff_text,
                self.config,
                user_id=message.author.id,
                channel_id=message.channel.id,
            )
            for chunk in core.split_for_discord(text):
                await message.channel.send(chunk)
            return
        if parsed_command is not None and parsed_command.name == "mcp":
            text = await asyncio.to_thread(
                commands.mcp_text,
                self.config,
                user_id=message.author.id,
                channel_id=message.channel.id,
            )
            for chunk in core.split_for_discord(text):
                await message.channel.send(chunk)
            return

        command_reply = commands.handle_command(
            message.content,
            self.config,
            user_id=message.author.id,
            channel_id=message.channel.id,
        )
        if command_reply is not None:
            for chunk in core.split_for_discord(command_reply):
                await message.channel.send(chunk)
            return

        if self.config.codex_worker.enabled:
            if self.codex_worker is None:
                await message.channel.send("Codex worker is enabled but not initialized.")
                return
            active_key = self._active_job_key(message.author.id, message.channel.id)
            self.active_worker_jobs[active_key] = ActiveWorkerJob(run_id="starting")
            async with message.channel.typing():
                try:
                    result = await asyncio.to_thread(
                        self.codex_worker.run,
                        message.content,
                        model_override=commands.worker_model_override(
                            self.config,
                            user_id=message.author.id,
                            channel_id=message.channel.id,
                        ),
                        reasoning_override=commands.worker_reasoning_override(
                            self.config,
                            user_id=message.author.id,
                            channel_id=message.channel.id,
                        ),
                        sandbox_override=commands.worker_sandbox_override(
                            self.config,
                            user_id=message.author.id,
                            channel_id=message.channel.id,
                        ),
                        cwd_override=commands.worker_cwd_override(
                            self.config,
                            user_id=message.author.id,
                            channel_id=message.channel.id,
                        ),
                    )
                finally:
                    self.active_worker_jobs.pop(active_key, None)
            if result.ok:
                for chunk in core.split_for_discord(result.last_message):
                    await message.channel.send(chunk)
                return
            detail = core.truncate_for_discord(result.error or "unknown error", limit=1500)
            await message.channel.send(f"Codex worker failed for run {result.run_id}: {detail}")
            return

        bridge = self.config.codex_bridge
        if not bridge.enabled or not bridge.dm_plain_text_to_codex:
            await message.channel.send("Codex bridge is disabled.")
            return

        pipe_result = await self._ensure_codex_pipe_log()
        if pipe_result is not None and not pipe_result.ok:
            await message.channel.send(f"Codex bridge pipe setup failed: {pipe_result.output_text()}")
            return
        log_path = core.default_codex_pipe_log_path()
        offset = await asyncio.to_thread(
            core.codex_pipe_log_offset,
            log_path,
        )
        send_result = await asyncio.to_thread(
            core.send_to_codex_tmux,
            message.content,
            target_tmux_pane=bridge.target_tmux_pane,
            submit_key=bridge.submit_key,
        )
        if not send_result.ok:
            await message.channel.send(f"Codex bridge send failed: {send_result.message}")
            return

        async with message.channel.typing():
            capture = await wait_for_codex_stream_reply(
                log_path,
                offset=offset,
                sent_text=message.content,
            )
        for chunk in core.split_for_discord(capture):
            await message.channel.send(chunk)

    @staticmethod
    def _active_job_key(user_id: int, channel_id: int) -> tuple[int, int]:
        return int(user_id), int(channel_id)

    def _cancel_active_job(self, key: tuple[int, int]) -> bool:
        active_job = self.active_worker_jobs.get(key)
        if active_job is None:
            return False
        active_job.cancel_requested = True
        if self.codex_worker is not None:
            self.codex_worker.cancel_current()
        return True


async def wait_for_codex_stream_reply(
    log_path: Path,
    *,
    offset: int,
    sent_text: str = "",
    wait_seconds: int = 60,
    poll_seconds: int = 2,
    stable_seconds: int = 4,
) -> str:
    last_reply = ""
    stable_for = 0
    deadline = asyncio.get_running_loop().time() + wait_seconds

    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(poll_seconds)
        stream = await asyncio.to_thread(core.read_codex_pipe_log_since, log_path, offset)
        reply = core.format_codex_stream_reply(stream, sent_text=sent_text, limit=None)
        if reply and reply == last_reply:
            stable_for += poll_seconds
        else:
            last_reply = reply
            stable_for = 0
        if last_reply and stable_for >= stable_seconds:
            return last_reply

    if last_reply:
        return last_reply
    return core.format_codex_reply_timeout()


async def wait_for_codex_reply_capture(
    target_tmux_pane: str,
    *,
    baseline: str,
    sent_text: str = "",
    wait_seconds: int = 60,
    poll_seconds: int = 2,
    stable_seconds: int = 4,
) -> str:
    last_reply = ""
    latest_capture = baseline
    stable_for = 0
    deadline = asyncio.get_running_loop().time() + wait_seconds

    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(poll_seconds)
        current = await asyncio.to_thread(
            core.capture_tmux_pane,
            target_tmux_pane=target_tmux_pane,
            lines=core.DEFAULT_CODEX_REPLY_CAPTURE_LINES,
            max_lines=core.MAX_CODEX_REPLY_CAPTURE_LINES,
        )
        latest_capture = current
        reply = core.format_codex_reply_capture(baseline, current, sent_text=sent_text)
        if reply and reply == last_reply:
            stable_for += poll_seconds
        else:
            last_reply = reply
            stable_for = 0
        if last_reply and stable_for >= stable_seconds:
            return last_reply

    if last_reply:
        return last_reply
    return core.format_codex_reply_timeout(latest_capture)


async def _guard(interaction: discord.Interaction, config: core.BotConfig) -> bool:
    is_dm = interaction.guild_id is None
    if core.is_authorized(
        config,
        user_id=interaction.user.id,
        channel_id=interaction.channel_id,
        is_dm=is_dm,
    ):
        return True
    await interaction.response.send_message("Not authorized for this bot.", ephemeral=True)
    return False


def register_commands(client: MobileAgentBot) -> None:
    @client.tree.command(name="ping", description="Check whether the bot is online.")
    async def ping(interaction: discord.Interaction) -> None:
        if not await _guard(interaction, client.config):
            return
        latency_ms = round(client.latency * 1000)
        host = platform.node() or "unknown-host"
        await interaction.response.send_message(f"online host={host} latency={latency_ms}ms", ephemeral=True)

    @client.tree.command(name="status", description="Show host, time, tailscale, and tmux summary.")
    async def status(interaction: discord.Interaction) -> None:
        if not await _guard(interaction, client.config):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(core.status_summary(client.config), ephemeral=True)

    @client.tree.command(name="tmux", description="List tmux sessions only; does not attach or run commands.")
    async def tmux(interaction: discord.Interaction) -> None:
        if not await _guard(interaction, client.config):
            return
        await interaction.response.send_message(core.tmux_sessions(client.config), ephemeral=True)

    @client.tree.command(name="ask", description="Append a request to the local ask queue.")
    @app_commands.describe(text="Message to append to var/ask_queue.jsonl")
    async def ask(interaction: discord.Interaction, text: str) -> None:
        if not await _guard(interaction, client.config):
            return
        queue_path = core.default_var_dir() / "ask_queue.jsonl"
        core.append_ask(
            queue_path,
            user_id=interaction.user.id,
            user_name=str(interaction.user),
            channel_id=interaction.channel_id or 0,
            text=text,
        )
        await interaction.response.send_message(f"Queued in {Path('var/ask_queue.jsonl')}", ephemeral=True)

    @client.tree.command(name="screen", description="Capture recent lines from the configured Codex tmux pane.")
    @app_commands.describe(lines="Recent tmux pane lines to capture; max 120.")
    async def screen(interaction: discord.Interaction, lines: int = core.DEFAULT_REPLY_FALLBACK_LINES) -> None:
        if not await _guard(interaction, client.config):
            return
        bridge = client.config.codex_bridge
        if not bridge.enabled:
            await interaction.response.send_message("Codex bridge is disabled.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        capture = await asyncio.to_thread(
            core.capture_tmux_pane,
            target_tmux_pane=bridge.target_tmux_pane,
            lines=lines,
        )
        await interaction.followup.send(core.truncate_for_discord(capture), ephemeral=True)


def main() -> None:
    config = core.load_config()
    bot = MobileAgentBot(config)
    bot.run(config.discord_token)
