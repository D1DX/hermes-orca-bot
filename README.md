# hermes-orca-bot

Let a Hermes agent reach its own Orca bot from any channel.

An agent that runs as an Orca bot has Orca's tools only inside its Orca chats. When you talk to the same agent somewhere else, such as Telegram, it can't see what its Orca side is doing or hand it work.

`hermes-orca-bot` is a small stdio MCP server that gives the agent three tools:

| Tool | What it does | Runs |
|---|---|---|
| `read_chat` | Reads the newest entries of the bot's Orca Home Chat | `orca agent read <home chat> --limit N` |
| `send_task` | Sends a task into the bot's Home Chat. Orca wakes the bot there, and it works with its Orca tools | `orca agent send <home chat> <text>` |
| `list_items` | Lists the bot's open items (`all: true` adds closed ones) | `orca bot item list --bot <name>` |

Each server is locked to the one bot named in its environment:

- No shell, no free command, no other bot. A tool takes only its own argument.
- The Home Chat is looked up from `orca bot chats` at each call, so a new Home Chat is picked up by itself.
- A task starts with a line saying who it speaks for. By default it is the agent's own note, not its owner's. With `ORCA_TASK_FROM=owner`, a task that passes `owner_words` quotes the owner's exact words and asks the bot to check them in its own session history (Hermes' `session_search`) before acting on them as the owner's request.
- Orca lets a bot write items only from one of its own chats. To get an item made, send it as a task; the bot makes it there.

It is one Python file using only the standard library (Python 3.9+).

## Set up

1. Run the agent on the same computer and as the same user as Orca, so the `orca` CLI reaches its bots.
2. Register the server as a stdio MCP server, once per agent, with that agent's bot name.

For example, in a Hermes profile's `config.yaml`:

```yaml
mcp_servers:
  orca:
    command: /path/to/hermes-orca-bot/examples/run-hermes-orca-bot.sh
    args: [MyBot]
    env:
      ORCA_BIN: /path/to/orca   # when orca is not on the agent's PATH
```

Hermes picks up the change in its next new session.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `ORCA_BOT` | (required) | The bot's name in Orca |
| `ORCA_BIN` | `orca` | The orca CLI |
| `ORCA_TIMEOUT` | `60` | Seconds one orca call may take |
| `ORCA_TASK_FROM` | `agent` | Who a sent task speaks for: `agent` or `owner` (choose `owner` only where whoever talks to the agent on its other channel is the bot's owner, and the bot's Orca chats can search the same session history) |

## Test

The tests run against a fake `orca`, never a live Orca:

```bash
python3 -m unittest discover -s tests
```

## License

MIT, see [LICENSE](LICENSE).
