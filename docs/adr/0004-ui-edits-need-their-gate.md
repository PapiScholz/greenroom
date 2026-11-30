# ADR-0004: UI edits need their gate open

- **Status:** accepted
- **Date:** 2026-11-30

## Context

The session map tells the model which gates exist, but it is only advice: the model edited stylesheets, components and animation code without opening `gate-design` or `gate-motion` (GitHub issue #1). A hook of the user's own, `skill-gate-read-guard.ps1`, tried to cover this and had three gaps: it only fired after a gate was already opened (so the case of never opening it passed), it only counted `Read` (a `cat` or `Get-Content` of a sub-skill did not count), and it ignored writes made through Bash or PowerShell.

## Decision

A `PreToolUse` hook, `python greenroom.py pretool`, on `Edit|Write|MultiEdit|Bash|PowerShell`. The file-to-gate mapping lives in the registry as an optional per-family `guard` field (`extensions`, and `content` with its own `extensions` and regex `patterns` matched against the text being written), so any family can use it. An edit to a matching file needs the family's gate opened in the session and at least one of its sub-skills read after the last opening. Otherwise the first attempt for each (session, gate, reason) exits 2 with an explanation on stderr and later ones pass; the record is `guard_blocks` in `state.json`. Shell writes only warn, once per session and gate. Any error exits 0: the hook never fails closed. `install.py` adds the hook and warns, without touching anything, when the legacy script is still present.

## Alternatives considered

| Alternative | Why it was rejected |
|---|---|
| Block every attempt until the gate is opened | The user chose to block once, to avoid lockouts when the gate cannot be opened or the file is not really UI work |
| Warn only, never block | A warning in context is the same advice the map already gives, and it was ignored |
| A hardcoded extension-to-gate mapping in the script | greenroom has no fixed families: the user's registry decides which gates exist, so the mapping belongs next to them |

## Consequences

- The first edit that breaks the rule is stopped, not the whole task; after that the model can proceed even without opening the gate. This is a nudge with teeth, not enforcement.
- The hook runs on every edit and shell call. The cheap path (no match on extension or content) does not read the transcript; a match scans it once.
- Content patterns are heuristics: `three` also matches the word in prose inside a `.html` file. The example list avoids very common tokens such as `transition:`.
- A shell command is judged by text: a path with a guarded extension plus a write indicator. It can warn on a command that does not really write UI (`cat a.css > b.txt`), and miss one that builds the path dynamically.
- The legacy `skill-gate-read-guard.ps1` would block a second time; the installer only warns about it because it belongs to the user.
- The hook depends on the transcript format that `scan_transcript()` already parses for `usage`.

## Sources

- [Claude Code hooks: PreToolUse, exit code 2 blocks the tool call and shows stderr to the model](https://code.claude.com/docs/en/hooks)
