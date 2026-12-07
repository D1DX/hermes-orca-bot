# hermes-orca-bot

A stdio MCP server giving a Hermes agent four tools over its own Orca bot: `read_chat`, `send_task`, `list_items`, `add_item`. The code is `src/hermes_orca_bot.py`, standard library only; each tool runs one fixed `orca` command for the bot named in `ORCA_BOT`, never a shell. Tests use a fake `orca`: `python3 -m unittest discover -s tests`.
