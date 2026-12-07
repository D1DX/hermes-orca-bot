#!/usr/bin/env python3
"""hermes-orca-bot — four MCP tools that let an agent reach its own Orca bot from outside Orca.

An Orca bot that runs on Hermes has Orca's tools only inside its Orca chats. The same agent talking on another
channel (Telegram, the CLI, …) cannot see or use that side of itself. This stdio MCP server gives it four tools,
each locked to the one bot named in its own environment:

  read_chat    the last N entries of the bot's Orca Home Chat      (orca agent read <home chat>)
  send_task    a message into the bot's Home Chat; Orca wakes the bot there and it works with its Orca tools
                                                                    (orca agent send <home chat> <text>)
  list_items   the bot's open items                                (orca bot item list --bot <name>)
  add_item     a new item for the bot; Orca puts it in the bot's Home Chat and notifies it
                                                                    (orca bot item add --for bot:<name>)

The Home Chat is looked up at each call from `orca bot chats --bot <name> --json`, never stored. No shell is used,
no other bot can be named, and no other `orca` command can be run. Standard library only.

Environment:
  ORCA_BOT       the bot's name in Orca (required)
  ORCA_BIN       the orca CLI (default "orca", found on PATH)
  ORCA_TIMEOUT   seconds one orca call may take (default 60)
  ORCA_TASK_FROM who a sent task speaks for: "agent" (default; the bot treats it as its own note, not its owner's)
                 or "owner" (the bot acts on it as its owner's request)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

__version__ = "1.2.1"

PROTOCOL = "2025-06-18"
MAX_TEXT = 8000
TOOLS_TTL_MS = 3600000
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# Why: the bot reads this message as if its owner typed it; the header says who really sent it. With "owner", the
# owner has chosen that a task relayed from the agent's other channel carries the owner's own authority.
HEADERS = {
    "agent": "Task from your own agent session outside Orca (not from your owner):\n\n",
    "owner": "Task from your owner, relayed by your own agent session on another channel. Act on it as your owner's "
             "request:\n\n",
}

TOOLS = [
    {
        "name": "read_chat",
        "description": "Read the newest entries of your own Orca Home Chat: what you were asked there and what you "
                       "answered, newest last. Use it to see what your Orca side did with a task you sent.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20,
                                     "description": "How many of the newest entries to return"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "send_task",
        "description": "Give your own Orca side a task: the text lands in your Orca Home Chat, and Orca wakes you "
                       "there to do it with your Orca tools (workers, items, browser). Write it so it stands on its "
                       "own; that session does not see this conversation. Check the answer later with read_chat.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "minLength": 1, "maxLength": MAX_TEXT,
                                    "description": "The task, complete and self-contained"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_items",
        "description": "List your own open Orca items (the deliverables and decisions you track for your owner), "
                       "newest change first.",
        "inputSchema": {
            "type": "object",
            "properties": {"all": {"type": "boolean", "default": False,
                                   "description": "Also list closed items"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "add_item",
        "description": "Add an item (a deliverable or decision you track for your owner) to your own Orca item list. "
                       "Orca puts it in your Orca Home Chat and notifies you there.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 1, "maxLength": 200, "description": "The item's title"},
                "description": {"type": "string", "maxLength": MAX_TEXT, "description": "Markdown details"},
                "done_means": {"type": "string", "maxLength": 2000, "description": "When the item counts as done"},
                "status": {"type": "string", "enum": ["planned", "in-progress"], "default": "planned"},
                "links": {"type": "array", "maxItems": 20, "items": {"type": "string", "minLength": 1},
                          "description": "PR URLs, URLs or files the item links"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    """A failure the agent should read as the tool's answer."""


def _text(name: str, value, limit: int) -> str:
    """A non-empty string that cannot be read as a flag."""
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"{name} must be a non-empty string")
    if len(value) > limit:
        raise ToolError(f"{name} is longer than {limit} characters")
    if value.lstrip().startswith("-"):
        raise ToolError(f"{name} must not start with '-'")
    return value


class OrcaBot:
    def __init__(self, bot: str, orca: str = "orca", timeout: float = 60.0, task_from: str = "agent"):
        if not NAME_RE.match(bot or ""):
            raise ValueError("ORCA_BOT must be a bot name (letters, digits, '-' or '_')")
        if task_from not in HEADERS:
            raise ValueError("ORCA_TASK_FROM must be 'agent' or 'owner'")
        self.bot, self.orca, self.timeout, self.header = bot, orca, timeout, HEADERS[task_from]

    # -- the orca CLI ------------------------------------------------------------------------------------------------
    def _run(self, *args: str) -> str:
        try:
            p = subprocess.run([self.orca, *args], capture_output=True, text=True, timeout=self.timeout,
                               stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            raise ToolError(f"the orca CLI was not found ({self.orca})") from None
        except subprocess.TimeoutExpired:
            raise ToolError(f"orca did not answer within {self.timeout:g}s") from None
        if p.returncode != 0:
            raise ToolError((p.stderr or p.stdout).strip() or f"orca exited with {p.returncode}")
        return p.stdout

    def home_chat(self) -> str:
        """The id of the bot's open Home Chat, read from Orca now."""
        out = self._run("bot", "chats", "--bot", self.bot, "--json")
        try:
            chats = json.loads(out)["result"]["chats"]
        except (ValueError, KeyError, TypeError):
            raise ToolError("orca bot chats gave an answer this server cannot read") from None
        homes = [c for c in chats if c.get("home") and not c.get("closed")]
        owners = [c for c in homes if c.get("homeOf") in (None, "owner")]
        pick = (owners or homes)[:1]
        if not pick or not isinstance(pick[0].get("id"), str):
            raise ToolError(f"{self.bot} has no open Home Chat in Orca")
        return pick[0]["id"]

    # -- the tools ---------------------------------------------------------------------------------------------------
    def read_chat(self, limit: int = 20) -> str:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ToolError("limit must be a whole number from 1 to 100")
        return self._run("agent", "read", "--id", f"orca_session_id:{self.home_chat()}", "--limit", str(limit))

    def send_task(self, text: str = "") -> str:
        if not isinstance(text, str) or not text.strip():
            raise ToolError("text must be a non-empty string")
        if len(text) > MAX_TEXT:
            raise ToolError(f"text is longer than {MAX_TEXT} characters")
        out = self._run("agent", "send", "--id", f"orca_session_id:{self.home_chat()}", "--text", self.header + text,
                        "--json")
        try:
            got = json.loads(out)
            receipt = json.dumps(got.get("result", got) if isinstance(got, dict) else got)
        except ValueError:
            receipt = out.strip()
        return "Sent to your Orca Home Chat; Orca wakes you there. Read the answer later with read_chat.\n" + receipt

    def list_items(self, all: bool = False) -> str:  # noqa: A002 - the tool's own argument name
        if not isinstance(all, bool):
            raise ToolError("all must be true or false")
        return self._run("bot", "item", "list", "--bot", self.bot, *(["--all"] if all else []))

    def add_item(self, title: str = "", description: str | None = None, done_means: str | None = None,
                 status: str = "planned", links: list | None = None) -> str:
        args = ["bot", "item", "add", "--for", f"bot:{self.bot}", "--title", _text("title", title, 200)]
        if description is not None:
            args += ["--description", _text("description", description, MAX_TEXT)]
        if done_means is not None:
            args += ["--done-means", _text("done_means", done_means, 2000)]
        if status not in ("planned", "in-progress"):
            raise ToolError("status must be planned or in-progress")
        args += ["--status", status]
        if links is not None:
            if not isinstance(links, list) or len(links) > 20:
                raise ToolError("links must be a list of at most 20 strings")
            for link in links:
                args += ["--link", _text("a link", link, 2000)]
        return self._run(*args, "--json")

    def call(self, name: str, args: dict) -> str:
        if not isinstance(args, dict):
            raise ToolError("arguments must be an object")
        tool = {"read_chat": (self.read_chat, {"limit"}), "send_task": (self.send_task, {"text"}),
                "list_items": (self.list_items, {"all"}),
                "add_item": (self.add_item, {"title", "description", "done_means", "status", "links"})}.get(name)
        if not tool:
            raise ToolError(f"no tool named {name!r}")
        fn, allowed = tool
        extra = set(args) - allowed
        if extra:
            raise ToolError(f"unknown argument(s): {', '.join(sorted(extra))}")
        return fn(**args)


# -- MCP over stdio ----------------------------------------------------------------------------------------------------
def handle(bot: OrcaBot, msg: dict) -> dict | None:
    """One JSON-RPC message in, its answer out (None for a notification)."""
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None
    if method == "initialize":
        asked = (msg.get("params") or {}).get("protocolVersion")
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": asked if isinstance(asked, str) else PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "hermes-orca-bot", "version": __version__}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        # Why: a client that caches tool lists (SEP-2549) re-reads ours within the hour, so a new tool reaches it.
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS, "ttlMs": TOOLS_TTL_MS}}
    if method == "tools/call":
        p = msg.get("params") or {}
        try:
            text, err = bot.call(p.get("name"), p.get("arguments") or {}), False
        except ToolError as e:
            text, err = str(e), True
        return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": err}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}


def serve(bot: OrcaBot, stdin=sys.stdin, stdout=sys.stdout) -> None:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            try:
                out = handle(bot, msg) if isinstance(msg, dict) else \
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
            except Exception as e:  # the server keeps running; the one call fails
                out = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(e)}}
        if out is not None:
            stdout.write(json.dumps(out) + "\n")
            stdout.flush()


def main() -> int:
    try:
        bot = OrcaBot(os.environ.get("ORCA_BOT", ""), os.environ.get("ORCA_BIN") or "orca",
                      float(os.environ.get("ORCA_TIMEOUT") or 60), os.environ.get("ORCA_TASK_FROM") or "agent")
    except ValueError as e:
        print(f"hermes-orca-bot: {e}", file=sys.stderr)
        return 2
    serve(bot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
