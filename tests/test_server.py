"""Tests for hermes-orca-bot against a fake `orca` CLI that records every call. Never the live system."""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
sys.path.insert(0, SRC)
import hermes_orca_bot as hob  # noqa: E402

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
log = os.environ["FAKE_ORCA_LOG"]
with open(log, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
mode = os.environ.get("FAKE_ORCA_MODE", "")
a = sys.argv[1:]
if mode == "fail":
    print("orca: not reachable", file=sys.stderr); sys.exit(1)
if a[:2] == ["bot", "chats"]:
    chats = [
        {"id": "old-home", "home": True, "homeOf": "owner", "closed": True},
        {"id": "other-chat", "home": False, "closed": False},
        {"id": "home-1", "home": True, "homeOf": "owner", "closed": False},
    ]
    if mode == "nohome":
        chats = chats[:2]
    print(json.dumps({"ok": True, "result": {"bot": a[3], "chats": chats}}))
elif a[:2] == ["agent", "read"]:
    print("state: done\nassistant: hello from " + a[3])
elif a[:2] == ["agent", "send"]:
    print(json.dumps({"ok": True, "result": {"accepted": True, "requestId": "req-1"}}))
elif a[:3] == ["bot", "item", "add"]:
    print(json.dumps({"ok": True, "result": {"item": {"number": 2}}}))
elif a[:3] == ["bot", "item", "list"]:
    print("#1 Planned  Tidy the docs")
else:
    print("unexpected", file=sys.stderr); sys.exit(3)
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.orca = os.path.join(self.dir.name, "orca")
        with open(self.orca, "w") as f:
            f.write(FAKE)
        os.chmod(self.orca, os.stat(self.orca).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.dir.name, "calls.log")
        os.environ["FAKE_ORCA_LOG"] = self.log
        os.environ.pop("FAKE_ORCA_MODE", None)
        self.bot = hob.OrcaBot("MyBot", self.orca, timeout=10)

    def tearDown(self):
        self.dir.cleanup()

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(x) for x in f]

    def call(self, name, args=None):
        out = hob.handle(self.bot, {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                    "params": {"name": name, "arguments": args or {}}})
        return out["result"]["content"][0]["text"], out["result"]["isError"]


class Tools(Base):
    def test_read_chat_uses_the_open_home_chat(self):
        text, err = self.call("read_chat", {"limit": 5})
        self.assertFalse(err)
        self.assertIn("hello from orca_session_id:home-1", text)
        self.assertEqual(self.calls(), [["bot", "chats", "--bot", "MyBot", "--json"],
                                        ["agent", "read", "--id", "orca_session_id:home-1", "--limit", "5"]])

    def test_send_task_sends_into_the_home_chat_with_the_header(self):
        text, err = self.call("send_task", {"text": "--all please tidy"})
        self.assertFalse(err)
        self.assertIn("req-1", text)
        send = self.calls()[-1]
        self.assertEqual(send[:4], ["agent", "send", "--id", "orca_session_id:home-1"])
        self.assertEqual(send[4], "--text")
        self.assertTrue(send[5].startswith(hob.HEADERS["agent"]))
        self.assertTrue(send[5].endswith("--all please tidy"))
        self.assertEqual(send[6:], ["--json"])

    def test_task_from_owner_uses_the_owner_header(self):
        self.bot = hob.OrcaBot("MyBot", self.orca, task_from="owner")
        self.call("send_task", {"text": "hi"})
        self.assertTrue(self.calls()[-1][5].startswith(hob.HEADERS["owner"]))
        with self.assertRaises(ValueError):
            hob.OrcaBot("MyBot", self.orca, task_from="anyone")

    def test_list_items_names_only_its_own_bot(self):
        text, err = self.call("list_items")
        self.assertFalse(err)
        self.assertIn("Tidy the docs", text)
        self.assertEqual(self.calls(), [["bot", "item", "list", "--bot", "MyBot"]])
        self.call("list_items", {"all": True})
        self.assertEqual(self.calls()[-1], ["bot", "item", "list", "--bot", "MyBot", "--all"])

    def test_add_item_makes_an_item_for_its_own_bot(self):
        text, err = self.call("add_item", {"title": "Test", "description": "d", "done_means": "m",
                                           "status": "planned", "links": ["https://example.com"]})
        self.assertFalse(err)
        self.assertIn('"number": 2', text)
        self.assertEqual(self.calls(), [["bot", "item", "add", "--for", "bot:MyBot", "--title", "Test",
                                         "--description", "d", "--done-means", "m", "--status", "planned",
                                         "--link", "https://example.com", "--json"]])

    def test_add_item_refuses_bad_fields_before_orca_runs(self):
        for args in [{}, {"title": " "}, {"title": "--bot x"}, {"title": "t", "status": "done"},
                     {"title": "t", "links": "x"}, {"title": "t", "links": ["-x"]}, {"title": "t", "for": "bot:X"},
                     {"title": "t", "description": "-d"}]:
            _, err = self.call("add_item", args)
            self.assertTrue(err, args)
        self.assertEqual(self.calls(), [])

    def test_no_other_bot_or_command_can_be_named(self):
        for name, args in [("list_items", {"bot": "Other"}), ("read_chat", {"id": "x"}),
                           ("send_task", {"text": "hi", "chat": "x"}), ("run", {"cmd": "ls"})]:
            text, err = self.call(name, args)
            self.assertTrue(err, name)
        self.assertEqual(self.calls(), [])

    def test_bad_arguments_are_refused_before_orca_runs(self):
        for name, args in [("read_chat", {"limit": 0}), ("read_chat", {"limit": 101}), ("read_chat", {"limit": "5"}),
                           ("read_chat", {"limit": True}), ("send_task", {"text": "  "}),
                           ("send_task", {"text": "x" * (hob.MAX_TEXT + 1)}), ("send_task", {}),
                           ("list_items", {"all": "yes"})]:
            _, err = self.call(name, args)
            self.assertTrue(err, (name, args))
        self.assertEqual(self.calls(), [])

    def test_no_open_home_chat_is_an_error_and_nothing_is_sent(self):
        os.environ["FAKE_ORCA_MODE"] = "nohome"
        text, err = self.call("send_task", {"text": "hi"})
        self.assertTrue(err)
        self.assertIn("no open Home Chat", text)
        self.assertEqual([c[:2] for c in self.calls()], [["bot", "chats"]])

    def test_an_orca_failure_reaches_the_agent_as_a_tool_error(self):
        os.environ["FAKE_ORCA_MODE"] = "fail"
        text, err = self.call("list_items")
        self.assertTrue(err)
        self.assertIn("not reachable", text)

    def test_a_missing_orca_is_a_tool_error(self):
        self.bot = hob.OrcaBot("MyBot", os.path.join(self.dir.name, "nope"))
        text, err = self.call("list_items")
        self.assertTrue(err)
        self.assertIn("not found", text)

    def test_the_bot_name_is_checked(self):
        for bad in ["", "a b", "../x", "-x", "x;y"]:
            with self.assertRaises(ValueError):
                hob.OrcaBot(bad)


class Protocol(Base):
    def test_a_session_over_stdio(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "nope"}]
        out = io.StringIO()
        hob.serve(self.bot, io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\nnot json\n"), out)
        got = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([g.get("id") for g in got], [1, 2, 3, None])
        self.assertEqual(got[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual([t["name"] for t in got[1]["result"]["tools"]], ["read_chat", "send_task", "list_items", "add_item"])
        self.assertEqual(got[1]["result"]["ttlMs"], hob.TOOLS_TTL_MS)
        self.assertEqual(got[2]["error"]["code"], -32601)
        self.assertEqual(got[3]["error"]["code"], -32700)

    def test_the_process_refuses_to_start_without_a_bot(self):
        env = {k: v for k, v in os.environ.items() if k != "ORCA_BOT"}
        p = subprocess.run([sys.executable, os.path.join(SRC, "hermes_orca_bot.py")], input="", env=env,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 2)
        self.assertIn("ORCA_BOT", p.stderr)

    def test_the_process_answers_a_call(self):
        env = dict(os.environ, ORCA_BOT="MyBot", ORCA_BIN=self.orca)
        req = json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                          "params": {"name": "list_items", "arguments": {}}})
        p = subprocess.run([sys.executable, os.path.join(SRC, "hermes_orca_bot.py")], input=req + "\n", env=env,
                           capture_output=True, text=True, timeout=10)
        got = json.loads(p.stdout)
        self.assertEqual(got["id"], 9)
        self.assertFalse(got["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
