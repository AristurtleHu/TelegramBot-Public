# /// script
# requires-python = ">=3.11"
# dependencies = ["telethon>=1.40"]
# ///
"""Daily Telegram group digest: fetch recent messages from configured chats,
summarize them with an LLM, and send the result to Saved Messages.

Usage:
    uv run main.py --list          # list all joined groups/channels to find chat names/IDs
    uv run main.py                 # generate the digest and send it
    uv run main.py --hours 12      # override the time window
    uv run main.py --dry           # print the digest without sending

Environment variables (take precedence over config.json, used by GitHub Actions):
    TG_API_ID / TG_API_HASH       Telegram application credentials
    TG_SESSION                    StringSession login string; uses a local session file if unset
    LLM_API_KEY                   fallback LLM API key if the env var named in config.json is unset
"""
import argparse
import asyncio
import json
import os
import re
import sys
import urllib.request
from html import escape
from datetime import datetime, timedelta, timezone
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession

HERE = Path(__file__).parent
CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))

PROMPT = """You are a group chat summarizer. Below are the messages from "{chat}" in the last {hours} hours (format: [time] sender: content).
Extract only information that is genuinely useful to group members and summarize it in concise bullet points, with each section heading in **bold**:
**1. Main topics discussed and conclusions**
**2. Important information / decisions / todos**
**3. People or links worth checking**

Requirements:
- Ignore anti-fraud notices, ads, spam, greetings, emoji, chain messages, and other low-value content
- Merge multiple messages about the same topic into one bullet instead of listing them one by one
- If there is no important information, output only "No important information"
- Do not make things up; only include what was mentioned. Output only the summary body.

{messages}"""


def summarize(chat: str, text: str, hours: int) -> str:
    """Call an OpenAI-compatible /chat/completions endpoint and return the summary text."""
    key = os.environ.get(CFG["api_key_env"]) or os.environ.get("LLM_API_KEY")
    payload = json.dumps({
        "model": CFG["model"],
        "messages": [{"role": "user", "content": PROMPT.format(chat=chat, hours=hours, messages=text)}],
        "max_tokens": CFG.get("max_tokens", 32768),  # reasoning models count hidden reasoning tokens against this
        **(
            {"reasoning_effort": CFG["reasoning_effort"]}
            if CFG.get("reasoning_effort")
            else {}
        ),
    }).encode("utf-8")
    req = urllib.request.Request(
        CFG["base_url"].rstrip("/") + "/chat/completions",
        data=payload,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.load(r)
    choice = data["choices"][0]
    out = (choice["message"].get("content") or "").strip()
    print(f"[info] {chat}: finish={choice.get('finish_reason')} usage={data.get('usage')}", file=sys.stderr)
    if not out:
        print(f"[warn] empty LLM response: finish={choice.get('finish_reason')} usage={data.get('usage')} msg_keys={list(choice['message'])}", file=sys.stderr)
    return out


def to_html(text: str) -> str:
    """Convert Markdown bold / # headings to Telegram HTML (Telegram does not render ## Markdown)."""
    def conv(line: str) -> str:
        line = escape(line.strip())
        line = re.sub(r"^[-*]\s+", "• ", line)
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
        return re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", line)
    return "\n".join(conv(l) for l in text.splitlines())


def split_msg(text: str, size: int = 3500) -> list[str]:
    """Split text into chunks under Telegram's 4096-character message limit by paragraph."""
    chunks, cur = [], ""
    for para in text.split("\n"):
        while len(para) > size:  # hard split an overlong paragraph
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(para[:size])
            para = para[size:]
        if len(cur) + len(para) + 1 > size:
            chunks.append(cur)
            cur = para
        else:
            cur = f"{cur}\n{para}" if cur else para
    if cur:
        chunks.append(cur)
    return chunks


async def resolve_chat(client: TelegramClient, name):
    """Match a group by numeric ID or exact/fuzzy name; fall back to username/invite entity."""
    dialogs = await client.get_dialogs()
    if isinstance(name, int) or str(name).lstrip("-").isdigit():
        want = int(name)
        for d in dialogs:
            if d.id == want:
                return d.entity, d.name
        return None, None
    for d in dialogs:
        if d.name == name:
            return d.entity, d.name
    for d in dialogs:
        if name.lower() in (d.name or "").lower():
            return d.entity, d.name
    try:
        ent = await client.get_entity(name)
        return ent, getattr(ent, "title", None) or name
    except Exception:
        return None, None


async def cmd_list(client: TelegramClient):
    for d in await client.get_dialogs():
        if d.is_group or d.is_channel:
            print(f"{d.name}\t(in dialogs) id={d.id}")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="list all groups/channels")
    ap.add_argument("--hours", type=int, default=CFG.get("hours", 24))
    ap.add_argument("--dry", action="store_true", help="print the digest without sending")
    args = ap.parse_args()

    api_id = int(os.environ.get("TG_API_ID") or CFG["api_id"])
    api_hash = os.environ.get("TG_API_HASH") or CFG["api_hash"]
    session_str = os.environ.get("TG_SESSION")
    session = StringSession(session_str) if session_str else str(HERE / "telegram")
    client = TelegramClient(session, api_id, api_hash)
    await client.start()  # first local run asks for phone/code; a valid StringSession logs in directly
    try:
        if args.list:
            await cmd_list(client)
            return

        since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
        today = datetime.now().strftime("%Y-%m-%d")
        blocks = []
        for name in CFG["chats"]:
            entity, real_name = await resolve_chat(client, name)
            if entity is None:
                print(f"[warn] chat not found: {name} (run --list to see chat names)", file=sys.stderr)
                continue
            lines = []
            async for m in client.iter_messages(entity, offset_date=since, reverse=True):
                text = (m.message or "").strip()
                if not text:
                    continue  # skip media-only messages (images, stickers, etc.)
                sender = await m.get_sender()
                who = getattr(sender, "first_name", None) or getattr(sender, "title", None) or str(m.sender_id)
                if getattr(sender, "last_name", None):
                    who = f"{sender.first_name} {sender.last_name}"
                lines.append(f"[{m.date.astimezone():%H:%M}] {who}: {text[:500]}")
            if not lines:
                blocks.append(f"<b>📌 {escape(real_name)}</b>\nNo text messages in the last {args.hours} hours.")
                continue
            print(f"[info] {real_name}: {len(lines)} messages", file=sys.stderr)
            summary = summarize(real_name, chr(10).join(lines), args.hours)
            blocks.append(f"<b>📌 {escape(real_name)}</b>\n{to_html(summary)}")

        report = f"<b>📊 Group Digest · {today}</b>\n\n" + "\n\n".join(blocks)
        if args.dry:
            print(report)
        else:
            for chunk in split_msg(report):
                await client.send_message("me", chunk, parse_mode="html")  # send to Saved Messages
            print(f"[ok] sent to Saved Messages ({len(report)} chars)", file=sys.stderr)
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
