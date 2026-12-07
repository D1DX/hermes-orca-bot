#!/bin/sh
# Example launcher: runs the server for one bot. The agent's config passes the bot's name.
#   usage: run-hermes-orca-bot.sh <bot name in Orca>
#   ORCA_BIN  the orca CLI, when it is not on the PATH the agent runs with
set -eu
ORCA_BOT="${1:?usage: run-hermes-orca-bot.sh <bot>}"
export ORCA_BOT
exec python3 -B "$(dirname "$0")/../src/hermes_orca_bot.py"
