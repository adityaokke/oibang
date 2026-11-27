# Oibang

"Oi, Bang!" A voice-first personal assistant for your laptop. It tracks tasks, reminds you, and helps plan your day, talking like a relaxed older brother. Claude is the brain, through the Claude Agent SDK.

| Phase | Status | What you get |
|---|---|---|
| 1 | done | Text chat, tasks and reminders in SQLite, desktop notification and sound |
| 2 | next | Wake word "Oi Bang", speech-to-text, Indonesian voice |
| 3 | later | Tray icon, chat window, start on login |

## Setup (Windows 11)

You need:

- [uv](https://docs.astral.sh/uv/)
- [Claude Code](https://code.claude.com), logged in with your Claude plan. Run `claude`, then `/login`.

Then, in this folder:

```powershell
uv python install 3.12        # uv's own Python (not the Microsoft Store one)
uv sync
copy config.example.toml config.toml   # then edit config.toml if you like
uv run oibang doctor --ping
```

`doctor` checks the config, the database, the speakers, a test toast notification, and one short message to Claude.

### Auth

In `config.toml`, under `[brain]`, set `auth`:

- **`subscription`** (default) uses the Claude Code login on this laptop. Usage counts against your Claude plan's limits. If `ANTHROPIC_API_KEY` is set in your shell, Oibang ignores it in this mode, so you never get billed to an API key by accident.
- **`api_key`** uses an Anthropic Console API key. Store it once with `uv run oibang set-key`; it goes into Windows Credential Manager, not into the config file. You can also set `ANTHROPIC_API_KEY`.

Oibang only uses the official SDK and CLI login. It never reads or reuses OAuth tokens itself. Subscription login is for your own personal use. If you share Oibang with anyone else, they must use `api_key`.

## Using it (Phase 1)

```powershell
uv run oibang          # text chat; reminders keep running in the background
uv run oibang run      # reminders only, no chat
```

Things to try:

- `ingetin gue meeting jam 3 sore`: the reminder rings 10 minutes before (`default_lead_minutes`)
- `besok pagi ingetin bayar listrik`
- `tiap hari kerja jam 9 ingetin standup`: recurring
- `tambahin tugas kirim laporan, deadline senin jam 5`
- `tunda 10 menit`: snoozes the reminder that just rang
- `hapus tugas kirim laporan`: Oibang asks first and deletes only after you say yes
- `hari ini ada apa aja?`: briefing

Chat commands: `/tugas`, `/pengingat`, `/baru` (fresh conversation; your data stays), `/keluar`.

When a reminder rings you get a Windows notification with **Tunda 10 menit** and **Selesai** buttons, plus an alert sound. During quiet hours (22:00–07:00 by default) you get only the notification.

Reminders are stored in the database, so they survive restarts. Any that came due while Oibang was closed ring once, marked "kelewatan". Ones missed by more than `missed_grace_hours` are skipped. Recurring ones move on to their next time.

## Where things live

| What | Where |
|---|---|
| Settings | `config.toml` (this folder) |
| Personality / system prompt | `prompts/persona.md` (edit freely; restart to apply) |
| Database and logs | `%LOCALAPPDATA%\Oibang\` (`oibang.db`, `logs\oibang.log`) |

The log does not include what you said unless `log_level = "DEBUG"`.

## Development

```powershell
uv run pytest            # unit tests; no Claude calls, time is faked
uv run python scripts/make_sounds.py   # regenerate assets/sounds/*.wav
```

Layout: `src/oibang/` contains:

- `brain/`: Claude session, tools, delete confirmation
- `tasks/`: SQLite, recurrence, briefing
- `scheduler/`
- `notify/`: toast, sound, announcer
- `audio/` (Phase 2)
- `ui/` (Phase 3)
