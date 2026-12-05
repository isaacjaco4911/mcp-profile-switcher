# MCP Profile Switcher (`mcp-switch`)

[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20(stdlib)-10B981)](#installation)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![AI Agent Skill](https://img.shields.io/badge/SKILL.md-Ready-1A3C6B)](skills/mcp-profile-switcher/SKILL.md)

[Español](README_es.md)

![MCP Profile Switcher Banner](assets/banner.png)

**Switch, sync, back up, and audit MCP server profiles across Claude Code, Claude Desktop, Cursor, Antigravity, Windsurf, Gemini CLI, Codex CLI, and project `.mcp.json` files — in one command.**

---

## Why This Exists

Every active MCP server injects tool definitions into your AI agent's context window before you even type your first prompt. Running 10–15 MCP servers at once across multiple coding agents burns thousands of tokens per chat and slows everything down — yet manually editing JSON files across `~/.claude.json`, `~/.cursor/mcp.json`, and `~/.gemini/config/mcp_config.json` is fragile and error-prone.

`mcp-profile-switcher` fixes this cleanly:
- **Switch profiles in 1 second:** `mcp-switch use lean` (0 servers) · `mcp-switch use coding` (GitHub + Postgres) · `mcp-switch use web` (Playwright + DevTools).
- **Safe by default:** `--dry-run` previews exact diffs, every write auto-creates a timestamped backup with 1-command `rollback`, and unrelated keys in `~/.claude.json` or `~/.gemini/settings.json` are never touched.
- **Built-in `doctor`:** Catches broken JSON, missing binaries on `PATH`, legacy `/sse` endpoints, plaintext secrets (masked safely), high preload token overhead, and config drift across agents.
- **Zero dependencies:** Pure Python 3.9+ standard library. Works as both a CLI (`mcp-switch`) and a portable AI agent skill (`skills/mcp-profile-switcher/SKILL.md`).

---

## Supported AI Agents

| Agent | Default Config Path | Read / Doctor | Profile Switch + Auto-Backup |
| :--- | :--- | :---: | :---: |
| **Antigravity** | `~/.gemini/config/mcp_config.json` | Yes | Yes |
| **Claude Code** | `~/.claude.json` (`mcpServers` only) | Yes | Yes |
| **Claude Desktop** | OS standard `claude_desktop_config.json` | Yes | Yes |
| **Cursor** | `~/.cursor/mcp.json` | Yes | Yes |
| **Windsurf** | `~/.codeium/windsurf/mcp_config.json` | Yes | Yes |
| **Gemini CLI** | `~/.gemini/settings.json` (`mcpServers` only) | Yes | Yes |
| **Project Local** | `./.mcp.json` | Yes | Yes |
| **Codex CLI** | `~/.codex/config.toml` | Yes | Read-only audit |

---

## Quick Start

### Installation

```bash
git clone https://github.com/isaacjaco4911/mcp-profile-switcher.git
cd mcp-profile-switcher
pip install -e .
```

Or run the standalone script directly without installing anything:

```bash
python skills/mcp-profile-switcher/scripts/mcp_switch.py scan
```

### Usage

```bash
# 1. Discover all installed AI agents and current MCP preload footprint
mcp-switch scan

# 2. Audit configs for broken commands, legacy /sse URLs, bloat, or plaintext secrets
mcp-switch doctor

# 3. Import all existing MCP servers into ~/.mcp-switch/store.json
mcp-switch init

# 4. Create focused profiles (using server names imported by `init`)
mcp-switch profile create coding --servers github,postgres
mcp-switch profile create web --servers playwright,chrome-devtools
mcp-switch profile list

# 5. Preview changes safely with --dry-run, then apply the exact same profile & agent scope
mcp-switch use coding --dry-run
mcp-switch use coding
mcp-switch use web --agent cursor,antigravity --dry-run
mcp-switch use web --agent cursor,antigravity

# 6. Instant rollback to the latest backup
mcp-switch rollback

# 7. Export a secret-redacted template to share with your team
mcp-switch export --redact --output team_profiles.json
```

> **Isolated dry testing:** Global flags (`--home`, `--cwd`, `--store`, `--json`) go **before** the subcommand. Pass **both** `--home` and `--cwd` so `.mcp.json` does not point at your current project:
> ```powershell
> # PowerShell
> mcp-switch --home "$env:TEMP\mcp_test_home" --cwd "$env:TEMP\mcp_test_proj" scan
> ```
> ```bash
> # Bash / zsh
> mcp-switch --home "$(mktemp -d)" --cwd "$(mktemp -d)" scan
> ```

---

## Use as an AI Agent Skill (`SKILL.md`)

This repository ships a portable, self-contained AI agent skill under [`skills/mcp-profile-switcher/`](skills/mcp-profile-switcher/SKILL.md) compatible with **Claude Code**, **Cursor**, **Codex CLI**, **Antigravity**, and **Gemini CLI**.

Copy `skills/mcp-profile-switcher/` into your agent's skills directory and ask your agent in plain English or Spanish:

- *"Scan all AI agents on my PC and run an MCP doctor check."*
- *"Switch my Cursor and Claude Code MCP configs to the `lean` profile (preview with dry-run first)."*

---

## Security & Privacy

- **Zero network calls** — runs 100% locally offline.
- **Secret redaction** — `scan`, `profile show`, `doctor`, and `export --redact` never echo secret values or tokens.
- **Non-destructive** — timestamped backups are created under `~/.mcp-switch/backups/<agent>/` before every write; unrelated JSON settings are preserved intact.

---

## Running Tests

All automated tests run inside isolated temporary directories and never modify your real home configs:

```bash
python -m unittest discover -s tests -v
```

---

## More AI Agent Skills by Isaac Chavez

Explore ready-to-use commercial and free AI agent skills on [Agensi (`agensi.io/creators/isaac-chavez`)](https://agensi.io/creators/isaac-chavez).

## License

[MIT](LICENSE) — Isaac Chavez
