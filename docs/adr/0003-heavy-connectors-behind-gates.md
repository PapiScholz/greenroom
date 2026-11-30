# ADR-0003: Keep heavy claude.ai connectors off, behind gates

- **Status:** accepted
- **Date:** 2026-11-30

## Context

claude.ai connectors (Neon 143 tools, Vercel 47, Resend 5, Supabase 1) load into every session of the Claude desktop app and cost context each time. The only switch the desktop app honors is its per-account connector toggle, which the model flips with `set_session_connector_enabled` (`{"connector": name or id, "enabled": bool}`). The toggle is also the default for new sessions, so a session that turns a connector on and forgets to turn it off leaks it into every later session.

## Decision

The registry gets a `connectors` list. Neon and Supabase use route `cli`: never turn the connector on, use `npx neonctl` / `npx supabase` from the gate. Vercel and Resend use route `toggle`: on when a task needs it, off before the task ends. The session map carries one line generated from the list. The `posttool` hook also reacts to `set_session_connector_enabled` and records connectors left on in `state.json`; the next session start adds a `LEAK:` line for any left on by another session.

## Alternatives considered

| Alternative | Why it was rejected |
|---|---|
| Per-repo `disabledMcpServers` in `~/.claude.json` | The desktop app ignores it for claude.ai connectors (only the CLI honors it). Measured on transcripts of the repos owl, Almacen and Sr-Lievito. |
| A rule written only as prose in registry `notes` | It was failing: all four connectors were on. |

## Consequences

- The switch is still executed by the model. greenroom does not enforce it; it states the rule in the map and detects the failure.
- A leak is caught at the next session start, not when it happens. Resume and compact re-run SessionStart in the same session, so entries from the same session are not leaks until they are 12 hours old.
- A failed tool call fires no PostToolUse, so a stale entry (connector switched off outside the tool, or gone) cannot clear itself; `greenroom.py connector-off <name>` removes it, and the LEAK line names that command.
- The PostToolUse matcher now includes the connector tool; a reinstall updates it in place, and adds `connectors` to a registry that lacks the key.

## Sources

- Measured on local session transcripts (see Alternatives); no public documentation covers how the desktop app handles `disabledMcpServers`.
