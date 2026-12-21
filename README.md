# Telegram Group Digest Bot

Daily digest of Telegram group chats: fetch recent messages from configured groups, summarize them with an LLM, and send the summary to your Telegram **Saved Messages**. It runs on GitHub Actions on a schedule, so no server or always-on computer is required.

## Features

- Reads group history with a Telegram **user session** (Telethon), not a Bot API token — works in any group your account is already a member of, without adding a bot
- Summarizes the last `hours` of messages per chat using any OpenAI-compatible `/chat/completions` endpoint
- Formats the summary for Telegram HTML (`<b>`, `•`) and splits long reports under Telegram's 4096-character limit
- Sends to Saved Messages, so the digest is available on any Telegram client
- Daily schedule on GitHub Actions (`09:00 UTC+8`) with manual trigger
- Local `--list` and `--dry` modes for setup and testing

## Files

| File | Purpose |
| --- | --- |
| `main.py` | Fetch group messages → call the LLM → format → send to Saved Messages |
| `login.py` | Local one-time login to generate a Telethon StringSession (`TG_SESSION`) |
| `config.json` | Chat IDs/names, time window, model name, API base URL, output settings |
| `.github/workflows/digest.yml` | Scheduled GitHub Actions run (daily + manual dispatch) |
| `.gitignore` | Ignores local session files and caches |

## Requirements

- [uv](https://docs.astral.sh/uv/) (`uv --version`)
- A Telegram account that is a member of the groups to summarize
- An LLM API key (OpenAI, Google Gemini's OpenAI-compatible endpoint, DeepSeek, or any OpenAI-compatible provider)
- Optional: [GitHub CLI](https://cli.github.com/) (`gh`) to create the repo and set secrets quickly

## Setup

### 1. Choose an LLM endpoint

Edit `config.json`:

```json
{
  "model": "gpt-6.3-astra",
  "base_url": "https://api.openai.com/v1",
  "api_key_env": "LLM_API_KEY",
  "max_tokens": 32768,
  "reasoning_effort": ""
}
```

- `base_url` is the OpenAI-compatible base URL, e.g. `https://api.openai.com/v1`, `https://api.deepseek.com`, or `https://generativelanguage.googleapis.com/v1beta/openai`.
- `api_key_env` names the environment variable read for the key; `LLM_API_KEY` is used as a fallback in the GitHub Actions workflow.
- `max_tokens` / `reasoning_effort`: the default `32768` leaves room for models that spend tokens on hidden reasoning; lower it if your provider has a smaller output limit. Set `reasoning_effort` (e.g. `"low"`) only if the model/provider supports it; otherwise leave it empty.

The prompt in `main.py` is written in English and asks for a three-section summary. Edit the `PROMPT` string to change output language or style.

### 2. Get Telegram API credentials

Go to <https://my.telegram.org> → **API development tools**, create an app, and copy `api_id` and `api_hash` into `config.json`.

### 3. Generate a session string

```bash
uv run login.py
```

Enter your phone number (including country code), the login code, and the 2FA password if enabled. The script prints a long StringSession — copy it; this is the `TG_SESSION` secret.

`login.py` does not save a local session file. To reuse the printed session locally, export it before running other commands:

```bash
export TG_SESSION="paste-the-string-here"
```

Otherwise `main.py` will prompt you to log in again and create a local (gitignored) `telegram.session` file.

List the groups/channels you are in:

```bash
uv run main.py --list
```

Put the target group IDs (recommended, e.g. `-100...`) or exact names into `config.json`:

```json
"chats": ["-1001234567890", "-1000987654321"]
```

### 4. Local test

```bash
uv run main.py --dry      # print the digest without sending
uv run main.py            # send to Saved Messages
```

Run without `--dry` locally only if your local account can send messages; otherwise test on Actions after setup. Check Telegram → Saved Messages on your phone.

### 5. Push to a private GitHub repo

Keep your configured copy in a **private** repository, not in a public fork. If you cloned this public repo, rename its remote first so `gh` can add the new private repo, then commit and push:

```bash
git remote rename origin upstream
git add .
git commit -m "chore: configure my telegram digest"
gh repo create telegram-digest --private --source=. --remote=origin --push
```

### 6. Add repository secrets

In the GitHub repo: **Settings → Secrets and variables → Actions → New repository secret**, or with `gh`. Run each command **without `--body`** so it prompts for the value interactively — that keeps secrets out of shell history and process arguments (paste the value and press Enter):

```bash
gh secret set TG_API_ID
gh secret set TG_API_HASH
gh secret set TG_SESSION
gh secret set LLM_API_KEY
```

(`--body "..."` also works, but the secret then lands in your shell history and `ps` output; avoid it for real credentials.)

Note: `login.py` reads `api_id`/`api_hash` from `config.json`, while Actions passes them through `TG_API_ID` / `TG_API_HASH`; both are supported by `main.py`.

### 7. Trigger a run

GitHub → **Actions → daily-digest → Run workflow**. Wait for the green check, then open Telegram → Saved Messages. After that, the workflow runs every day at `0 1 * * *` UTC (09:00 UTC+8).

## Configuration Reference

| Key | Description |
| --- | --- |
| `api_id`, `api_hash` | Telegram API credentials (also read from `TG_API_ID` / `TG_API_HASH` env vars) |
| `chats` | Array of chat IDs (numbers or numeric strings like `"-100..."`) or exact/substring group names |
| `hours` | Time window to fetch, default `24` (override with `--hours N`) |
| `model` | Model name passed to `/chat/completions` |
| `base_url` | OpenAI-compatible API base URL (without `/chat/completions`) |
| `api_key_env` | Environment variable name that holds the LLM API key; falls back to `LLM_API_KEY` |
| `max_tokens` | Max output tokens (default `32768`; lower it for models with smaller limits) |
| `reasoning_effort` | Optional; sent to `/chat/completions` only when non-empty |

## How It Works

1. `main.py` connects with Telethon using `TG_SESSION` (or a local session file).
2. For each chat in `chats`, it fetches messages newer than `now - hours`, keeps text messages, and formats lines as `[HH:MM] Sender: text` (truncated to 500 characters per message).
3. The transcript is sent to `{base_url}/chat/completions` with `Authorization: Bearer <key>` and `max_tokens`. The prompt asks for: main topics/conclusions, important info/decisions/todos, and people/links worth checking; spam, ads, greetings, and repeated messages are ignored.
4. The Markdown-ish response is converted to Telegram HTML: `**bold**` and `# heading` → `<b>...</b>`, `-`/`*` bullets → `•`, HTML escaped.
5. The report is split into chunks under 3500 characters and sent to `me` (`parse_mode="html"`).

## Limitations and Notes

- **Not real-time**: the workflow runs once a day; messages arriving during the run are included in the next run.
- **Only text messages**: images, stickers, voice notes, polls, and other media without text are skipped. Each message is capped at 500 characters.
- **LLM privacy**: group messages are sent to a third-party LLM provider. Check the provider's data-retention/training policy; use paid or opt-out tiers if needed, and only summarize groups whose content you are comfortable sending to that provider.
- **Prompt injection**: group content is untrusted text and could try to steer the summary. This bot is read-only and only posts to your Saved Messages, so keep it that way — do not extend it with tools that send group messages or delete data without validating content.
- **GitHub Actions**: cron runs in UTC and may start a few minutes late. Scheduled workflows in repositories with no activity for 60 days are disabled until you manually run one or push a commit. Private repos have a monthly Actions minutes quota; one small daily job is typically well within it.
- **Local scheduling** (if a computer is always on at that time): schedule `uv run main.py` with Task Scheduler / cron instead of Actions.

## Security

- `TG_SESSION` is **full access to your Telegram account**. Never commit it or share it. Store it only as a GitHub secret or local environment variable/ignored session file. If it leaks, open Telegram → **Devices**, terminate the session, then regenerate with `uv run login.py` and update the secret.
- `*.session*`, `*.pyc`, `__pycache__/`, and `.env` are gitignored. `config.json` should not contain your API keys in a public repo; use secrets/env vars (`LLM_API_KEY`).
- Keep the repository private if chat IDs or summaries are sensitive.
- API credentials and session strings can expire or be revoked if you change your password/2FA; regenerate `TG_SESSION` as needed.
- Never commit a filled-in `config.json` with real chat IDs to a public repository.
