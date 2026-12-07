# Contributing

Issues and pull requests are welcome.

- Keep it one file and standard library only.
- Keep every tool locked to the one bot in `ORCA_BOT`: no shell, no free command, no other bot.
- Add or update a test in `tests/` for every change. Tests run against a fake `orca`, never a live Orca. Run `python3 -m unittest discover -s tests`, and keep it green.
