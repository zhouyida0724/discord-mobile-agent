# Discord Mobile Agent

English | [中文](#中文)

Discord Mobile Agent is a small self-hosted Discord bot that lets you control a
local Codex CLI worker from Discord DM on your phone.

It is designed for one trusted user, a private bot token, and a local machine
running Codex CLI. Bot-local commands use `!`, for example `!help` and `!mode`.

## What It Is

- A Discord DM control surface for `codex exec`.
- A local Python bot using `discord.py`.
- A mobile-friendly command router with Discord native select menus/buttons.
- A safe wrapper around fixed commands such as git diff, Codex review, and
  draft-only AGENTS.md generation.

## What It Is Not

- Not an official Codex or OpenAI API product.
- Not a multi-user hosted service.
- Not a way to expose arbitrary shell execution through Discord.
- Not an implementation of interactive Codex approval prompts. The worker keeps
  `approval_policy: "never"` by default.

## Quick Start

1. Create a Discord application and bot in the Discord Developer Portal.
2. Copy the bot token. Keep it out of git.
3. Clone this repo on the machine where Codex CLI is installed and logged in.

```sh
git clone https://github.com/zhouyida0724/discord-mobile-agent.git
cd discord-mobile-agent
./scripts/bootstrap.sh
```

Edit the generated config:

```sh
$EDITOR ~/.config/discord-mobile-agent/config.json
```

Then validate and install the user service:

```sh
./scripts/check-deploy.sh && ./scripts/install-service.sh --start
```

That is the normal one-command deploy after config is edited:

```sh
./scripts/bootstrap.sh && ./scripts/check-deploy.sh && ./scripts/install-service.sh --start
```

## Discord Setup

In the Discord Developer Portal:

- Create an application and bot.
- Enable the Message Content Intent if you want plain DM text to become worker
  prompts.
- Invite the bot with the `bot` scope. Start with minimal permissions.
- Put your own Discord user ID in `allowed_user_ids`.

## Config

Real config lives outside the repo:

```text
~/.config/discord-mobile-agent/config.json
```

Start from `config.example.json`. The deployment check reads this file and
fails if required fields are still placeholders.

Required fields:

| Field | Required? | How to get it |
| --- | --- | --- |
| `discord_token` | Yes | Discord Developer Portal -> your application -> Bot -> Reset/Copy Token. Store the raw token only, never `Bot ...` or an Authorization header. |
| `allowed_user_ids` | Yes | In Discord, enable Developer Mode, right-click your user, Copy User ID. DM use only checks this list. |
| `codex_worker.codex_path` | Yes | Run `which codex`. For services, prefer the absolute path, for example `/opt/homebrew/bin/codex` or an nvm path. |
| `codex_worker.cwd` | Yes | The default project directory. Run `pwd` inside the project you want Codex to work in. |
| `codex_commands.project_roots` | Yes | A whitelist of directories available in `!projects`. Add only directories you trust Codex to work in. |

Optional fields:

| Field | Optional use |
| --- | --- |
| `guild_id` | Speeds up Discord slash-command registration for one server. DM text commands do not require it. |
| `allowed_channel_ids` | Restricts server-channel use. DM use does not require it. |
| `proxy_url` | HTTP proxy for Discord connectivity, for example `http://127.0.0.1:7890`. Leave empty if not needed. |
| `codex_worker.model` | Default model override. Leave empty to use Codex CLI defaults; use `!model` for mobile switching. |
| `codex_worker.sandbox` | Default sandbox, usually `workspace-write` or `read-only`. |
| `codex_worker.timeout_seconds` | Maximum duration of one worker request. |
| `codex_worker.run_dir` | Where request logs and artifacts are stored. Keep it under this repo's ignored `var/` directory. |
| `codex_commands.model_options` | Models shown by `!model`. |
| `codex_commands.reasoning_options` | Reasoning efforts shown by `!model`. |
| `codex_bridge` | Legacy tmux fallback. Leave disabled for the normal non-tmux worker path. |

Codex setup values:

```sh
codex --version       # confirm Codex CLI is installed
codex login           # log in on this machine if needed
which codex           # use this for codex_worker.codex_path
pwd                   # run inside your project for codex_worker.cwd
git rev-parse --show-toplevel  # useful project root for project_roots
```

Keep `codex_worker.approval_policy` as `never` for this bot path. `codex exec`
does not support interactive approval prompts, so this bot uses preset modes
instead of CLI-style approval popups.

Minimal safe shape:

```json
{
  "discord_token": "PASTE_DISCORD_BOT_TOKEN_HERE",
  "allowed_user_ids": [123456789012345678],
  "codex_worker": {
    "enabled": true,
    "codex_path": "codex",
    "cwd": "/path/to/your/project",
    "sandbox": "workspace-write",
    "approval_policy": "never"
  },
  "codex_commands": {
    "enabled": true,
    "prefixes": ["!", "//"],
    "project_roots": ["/path/to/your/project"]
  }
}
```

## Commands

Send these in DM:

- `!help`: show command help.
- `!status`: show bot and worker status without secrets.
- `!worker`: show active cwd, model, reasoning, sandbox, mode, profile, and
  session state.
- `!mode`: choose a mobile preset: `safe`, `dev`, `auto`, or `research`.
- `!cwd`: show current configured and active worker directory.
- `!projects`: switch cwd from the configured whitelist and reset session id.
- `!model`: choose model and reasoning effort with native select menus.
- `!permissions`: choose safe sandbox only: `workspace-write` or `read-only`.
- `!diff`: show concise git status/diff for the active cwd.
- `!review`: run fixed `codex review --uncommitted` for the active cwd.
- `!runs`: show the latest worker runs.
- `!new`: confirm starting a new worker session.
- `!resume`: select a previous worker session candidate.
- `!profile`: choose a bot-side worker profile.
- `!agent`: explanation only; it does not control Codex TUI `/agent`.
- `!init`: generate an `AGENTS.md` draft only under `var/init-drafts`; manual
  local review/apply is required.
- `!cancel`: cancel an active worker job after button confirmation.

Plain DM text that does not start with a known command prefix goes to the Codex
worker.

## Service Commands

```sh
./scripts/run.sh                 # foreground
./scripts/start.sh               # simple nohup fallback
./scripts/stop.sh                # stop launchd/nohup process when safe
./scripts/status.sh              # local status summary
./scripts/check-deploy.sh        # validate config and dependencies
./scripts/install-service.sh --start
```

`install-service.sh` installs:

- macOS: `~/Library/LaunchAgents/ai.discord-mobile-agent.plist`
- Linux: `~/.config/systemd/user/discord-mobile-agent.service`

## Security Notes

- The real token is stored outside the repo.
- `var/` runtime logs, runs, sessions, and drafts are ignored by git.
- Commands use fixed argv with `shell=False` where Python invokes subprocesses.
- `!projects` only allows configured project roots.
- `!init` is draft-only by default and never overwrites `AGENTS.md` from
  Discord.
- Do not run this bot for untrusted Discord users.

## Deploy On Another Machine

Install Python 3.10+ and Codex CLI, then login to Codex on that machine:

```sh
codex login
which codex
codex --version
```

Set these machine-specific config fields:

- `codex_worker.codex_path`
- `codex_worker.cwd`
- `codex_commands.project_roots`

Use absolute paths for services because launchd/systemd may not load your
interactive shell PATH.

Run:

```sh
./scripts/bootstrap.sh
./scripts/check-deploy.sh
./scripts/install-service.sh --start
```

## 中文

Discord Mobile Agent 是一个自托管 Discord 机器人，让你在手机 Discord DM
里控制本机的 Codex CLI worker。

它适合单个可信用户使用。命令以 `!` 开头，例如 `!help`、`!mode`。

## 它是什么

- `codex exec` 的 Discord DM 控制面。
- 基于 `discord.py` 的本地 Python bot。
- 支持手机友好的 Discord 原生菜单和按钮。
- 对 git diff、Codex review、AGENTS.md draft 等操作做了安全封装。

## 它不是什么

- 不是 Codex 或 OpenAI 官方 API 产品。
- 不是多用户托管服务。
- 不提供任意 shell 执行入口。
- 不实现 Codex 交互式 approval。默认仍使用 `approval_policy: "never"`。

## 快速开始

1. 在 Discord Developer Portal 创建 application 和 bot。
2. 复制 bot token，注意不要提交到 git。
3. 在已安装并登录 Codex CLI 的机器上 clone 本仓库。

```sh
git clone https://github.com/zhouyida0724/discord-mobile-agent.git
cd discord-mobile-agent
./scripts/bootstrap.sh
```

编辑生成的配置：

```sh
$EDITOR ~/.config/discord-mobile-agent/config.json
```

然后检查并安装用户服务：

```sh
./scripts/check-deploy.sh && ./scripts/install-service.sh --start
```

配置完成后，一键部署命令是：

```sh
./scripts/bootstrap.sh && ./scripts/check-deploy.sh && ./scripts/install-service.sh --start
```

## Discord 配置

在 Discord Developer Portal：

- 创建 application 和 bot。
- 如果希望普通 DM 文本进入 worker，启用 Message Content Intent。
- 使用 `bot` scope 邀请 bot，权限尽量最小。
- 把你的 Discord user ID 填进 `allowed_user_ids`。

## 配置文件

真实配置在仓库外：

```text
~/.config/discord-mobile-agent/config.json
```

从 `config.example.json` 复制。`check-deploy.sh` 会读取这个文件，如果必填项
仍是占位符会失败。

必填字段：

| 字段 | 是否必填 | 如何获得 |
| --- | --- | --- |
| `discord_token` | 是 | Discord Developer Portal -> application -> Bot -> Reset/Copy Token。只填原始 token，不要填 `Bot ...` 或 Authorization header。 |
| `allowed_user_ids` | 是 | Discord 开启 Developer Mode，右键你的用户，Copy User ID。DM 使用只检查这个列表。 |
| `codex_worker.codex_path` | 是 | 运行 `which codex`。作为系统服务运行时建议使用绝对路径。 |
| `codex_worker.cwd` | 是 | 默认项目目录。在希望 Codex 工作的项目目录里运行 `pwd`。 |
| `codex_commands.project_roots` | 是 | `!projects` 可切换目录白名单。只加入你信任 Codex 操作的目录。 |

可选字段：

| 字段 | 用途 |
| --- | --- |
| `guild_id` | 加快某个 Discord server 的 slash command 注册；DM 文本命令不需要。 |
| `allowed_channel_ids` | 限制 server channel 使用；DM 使用不需要。 |
| `proxy_url` | Discord 连接代理，例如 `http://127.0.0.1:7890`；不需要就留空。 |
| `codex_worker.model` | 默认模型覆盖；留空使用 Codex 默认值，也可以用 `!model` 在手机上切换。 |
| `codex_worker.sandbox` | 默认 sandbox，通常是 `workspace-write` 或 `read-only`。 |
| `codex_worker.timeout_seconds` | 单次 worker 请求最大运行时间。 |
| `codex_worker.run_dir` | 请求日志和产物目录，建议放在本仓库被忽略的 `var/` 下。 |
| `codex_commands.model_options` | `!model` 菜单展示的模型列表。 |
| `codex_commands.reasoning_options` | `!model` 菜单展示的思考深度列表。 |
| `codex_bridge` | 旧 tmux fallback；普通非 tmux worker 路径保持 disabled。 |

Codex 相关值这样获取：

```sh
codex --version       # 确认 Codex CLI 已安装
codex login           # 如有需要，在这台机器登录 Codex
which codex           # 填入 codex_worker.codex_path
pwd                   # 在项目目录运行，填入 codex_worker.cwd
git rev-parse --show-toplevel  # 可作为 project_roots 的项目根目录
```

本 bot 路径请保持 `codex_worker.approval_policy` 为 `never`。`codex exec`
不支持交互式 approval prompt，所以这里使用 `!mode` / `!permissions`
预设，而不是 CLI 那种运行中弹窗审批。

## DM 命令

- `!help`：显示帮助。
- `!status`：显示 bot/worker 状态，不泄露 token。
- `!worker`：显示 cwd、model、reasoning、sandbox、mode、profile、session。
- `!mode`：选择手机工作模式：`safe`、`dev`、`auto`、`research`。
- `!cwd`：显示当前 worker 目录。
- `!projects`：从白名单切换项目目录，并清空 session id。
- `!model`：用原生菜单选择 model 和 reasoning effort。
- `!permissions`：选择安全 sandbox：`workspace-write` 或 `read-only`。
- `!diff`：显示当前项目 git 状态和 diff 摘要。
- `!review`：运行固定 `codex review --uncommitted`。
- `!runs`：显示最近 worker runs。
- `!new`：按钮确认开启新 worker session。
- `!resume`：选择可恢复 session。
- `!profile`：选择 bot 侧 worker profile。
- `!agent`：只返回说明，不控制 Codex TUI `/agent`。
- `!init`：只生成 `AGENTS.md` draft 到 `var/init-drafts`，需要本机人工 review/apply。
- `!cancel`：有 active job 时按钮确认取消。

不以已知命令前缀开头的普通 DM 文本会进入 Codex worker。

## 服务命令

```sh
./scripts/run.sh
./scripts/start.sh
./scripts/stop.sh
./scripts/status.sh
./scripts/check-deploy.sh
./scripts/install-service.sh --start
```

`install-service.sh` 会安装：

- macOS：`~/Library/LaunchAgents/ai.discord-mobile-agent.plist`
- Linux：`~/.config/systemd/user/discord-mobile-agent.service`

## 安全说明

- 真实 token 放在仓库外。
- `var/` 下的日志、runs、session、draft 默认被 git 忽略。
- 子进程使用固定 argv，避免任意 shell。
- `!projects` 只能选择配置中的白名单目录。
- `!init` 默认只生成 draft，不会从 Discord 直接覆盖 `AGENTS.md`。
- 不要把 bot 开给不可信 Discord 用户。
