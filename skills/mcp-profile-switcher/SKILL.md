---
name: MCP Profile Switcher
description: Switch, sync, backup, rollback, and audit MCP server profiles across Claude Code, Claude Desktop, Cursor, Antigravity, Windsurf, Gemini CLI, Codex CLI, and project .mcp.json files with one command.
summary: Switch MCP server profiles across all your AI coding agents in one command, cut hidden context-token bloat, auto-backup configs, and run safety audits.
version: 0.1.2
tags:
  - mcp
  - ai-agents
  - claude-code
  - cursor
  - codex
  - antigravity
  - workflow-automation
  - developer-tools
keywords:
  - mcp profile switcher
  - toggle mcp servers
  - switch mcp config claude cursor
  - mcp config doctor
  - reduce mcp token bloat
use_cases:
  - Switch between lean, coding, web, and full MCP server profiles across multiple AI agents at once
  - Audit all detected AI agent MCP configs for missing executables, invalid URLs, token bloat, and plaintext secrets
  - Safely roll back MCP config edits using automatic timestamped backups
  - Export secret-redacted MCP profile templates to share with a team
---

# MCP Profile Switcher

Manage MCP server profiles across **Claude Code**, **Claude Desktop**, **Cursor**, **Antigravity**, **Windsurf**, **Gemini CLI**, **Codex CLI** (read-only audit), and project-local `.mcp.json` using a single zero-dependency Python 3.9+ script (`scripts/mcp_switch.py`).

> **Safety rules**
> - Always run `scan` or `use <profile> --dry-run` first so the user sees exact additions/removals before modifying any agent config file.
> - Every write automatically creates a timestamped backup in `~/.mcp-switch/backups/<agent>/` and preserves all non-MCP keys (such as settings in `~/.claude.json` and `~/.gemini/settings.json`).
> - Never print plaintext API keys or tokens; `scan`, `profile show`, `doctor`, and `export --redact` automatically mask secret-like values.

---

## Local Requirements

- **Python 3.9+** (standard library only — zero external packages to install).

---

## Step-by-Step Workflow

Run `scripts/mcp_switch.py` unchanged from a temporary file (or via installed `mcp-switch` CLI):

### 1. Discover Agents & Current MCP Footprint
```bash
python <script> scan
```
Reports every detected agent config file, active server count, transport (`stdio` / `http`), and estimated preload token overhead.

### 2. Audit Health & Risks (`doctor`)
```bash
python <script> doctor
```
Detects malformed JSON, missing local executables on `PATH`, legacy `/sse` endpoints, plaintext secrets (field paths only, never secret values), divergent configs across agents, and high server counts (`>6`).

### 3. Initialize Profile Store & Create Focused Profiles
```bash
python <script> init
python <script> profile create coding --servers <server1>,<server2>
python <script> profile list
```
`init` imports all currently configured servers into `~/.mcp-switch/store.json` and automatically creates `full` (all servers) and `lean` (0 servers). Use server names shown by `scan` or `profile list` when creating custom profiles.

### 4. Preview & Switch Profiles Safely
Always preview with `--dry-run` using the **same profile and `--agent` target**, then confirm with the user before applying:
```bash
python <script> use coding --dry-run
python <script> use coding
python <script> use lean --agent cursor,claude-code --dry-run
python <script> use lean --agent cursor,claude-code
```

> **Isolated testing:** Global flags (`--home`, `--cwd`, `--store`, `--json`) go **before** the subcommand. Always pass both `--home` and `--cwd` when testing in a temp directory so project `.mcp.json` is isolated too.

### 5. Instant Rollback
Restore the latest automatic backup for one or all agents at any time:
```bash
python <script> rollback
python <script> rollback --agent antigravity
```

### 6. Shareable Redacted Export
```bash
python <script> export --redact --output team_profiles.json
```

---

## Example Prompts

**English**
- *"Scan all AI agents on my PC and show which MCP servers are burning context tokens."*
- *"Run an MCP doctor check across Claude Code, Cursor, and Antigravity."*
- *"Switch my MCP servers to a `lean` profile (preview with dry-run first)."*

**Español**
- *"Escanea todos mis agentes de IA en este PC y audita mis servidores MCP con `doctor`."*
- *"Crea un perfil `coding` con solo mis servidores de GitHub y Postgres y aplícalo con respaldo previo."*
