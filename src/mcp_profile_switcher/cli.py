#!/usr/bin/env python3
"""mcp-profile-switcher: Switch, sync, backup & audit MCP server profiles
across Claude Code, Claude Desktop, Cursor, Antigravity, Windsurf, Gemini CLI,
Codex CLI, and project .mcp.json — zero third-party dependencies (<20 KB).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import re
import shutil
import sys
from typing import Any

__version__ = "0.1.0"

_SECRET_KEY_RE = re.compile(r"(key|token|secret|pass|pwd|auth|bearer|cookie|cred)", re.I)
_SECRET_VAL_RE = re.compile(r"^(sk-|pk_|ghp_|gho_|xox[bap]-|AIza|eyJ|AKIA|glpat-)")
_BLOAT_LIMIT = 6
_TOK_PER_SERVER = 750


def _agent_targets(home: Path, cwd: Path, sys_name: str | None = None) -> dict[str, dict[str, Any]]:
    os_name = (sys_name or platform.system()).lower()
    if os_name == "windows":
        claude_desk = home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    elif os_name == "darwin":
        claude_desk = home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        claude_desk = home / ".config" / "Claude" / "claude_desktop_config.json"
    return {
        "antigravity": {"path": home / ".gemini" / "config" / "mcp_config.json", "fmt": "json", "key": "mcpServers"},
        "claude-code": {"path": home / ".claude.json", "fmt": "json", "key": "mcpServers"},
        "claude-desktop": {"path": claude_desk, "fmt": "json", "key": "mcpServers"},
        "cursor": {"path": home / ".cursor" / "mcp.json", "fmt": "json", "key": "mcpServers"},
        "windsurf": {"path": home / ".codeium" / "windsurf" / "mcp_config.json", "fmt": "json", "key": "mcpServers"},
        "gemini-cli": {"path": home / ".gemini" / "settings.json", "fmt": "json", "key": "mcpServers"},
        "codex-cli": {"path": home / ".codex" / "config.toml", "fmt": "toml", "key": "mcp_servers"},
        "project": {"path": cwd / ".mcp.json", "fmt": "json", "key": "mcpServers"},
    }


def _read_json(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, None
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {}, None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, f"Invalid JSON at line {e.lineno}, col {e.colno}: {e.msg}"
    return (data, None) if isinstance(data, dict) else (None, "Config root must be a JSON object.")


def _parse_codex_toml(path: Path) -> dict[str, dict[str, Any]]:
    servers: dict[str, dict[str, Any]] = {}
    cur: str | None = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^\[mcp_servers\.([A-Za-z0-9_\-]+|\"[^\"]+\"|'[^']+')\]$", s)
        if m:
            cur = m.group(1).strip("\"'")
            servers.setdefault(cur, {})
        elif s.startswith("["):
            cur = None
        elif cur and "=" in s:
            k, v = (x.strip() for x in s.split("=", 1))
            if k in ("command", "url"):
                servers[cur][k] = v.strip("\"'")
    return servers


def _transport(cfg: Any) -> str:
    if isinstance(cfg, dict):
        return "http" if (cfg.get("url") or cfg.get("serverUrl")) else ("stdio" if cfg.get("command") else "unknown")
    return "unknown"


def _redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("<REDACTED>" if isinstance(v, str) and (_SECRET_KEY_RE.search(str(k)) or _SECRET_VAL_RE.match(v.strip())) else _redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact(x) for x in obj]
    return "<REDACTED>" if isinstance(obj, str) and _SECRET_VAL_RE.match(obj.strip()) else obj


def _find_secrets(obj: Any, prefix: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, str) and v.strip() and not v.strip().startswith(("${", "<")):
                if _SECRET_KEY_RE.search(str(k)) or _SECRET_VAL_RE.match(v.strip()):
                    hits.append(p)
            else:
                hits.extend(_find_secrets(v, p))
    elif isinstance(obj, list):
        for i, x in enumerate(obj):
            hits.extend(_find_secrets(x, f"{prefix}[{i}]"))
    return hits


def _load_store(store_dir: Path) -> dict[str, Any]:
    fp = store_dir / "store.json"
    if not fp.is_file():
        return {"version": 1, "registry": {}, "profiles": {"lean": []}}
    data, err = _read_json(fp)
    if err or data is None:
        raise ValueError(f"Corrupted store {fp}: {err}")
    data.setdefault("registry", {})
    data.setdefault("profiles", {"lean": []})
    return data


def _save_store(store_dir: Path, data: dict[str, Any]) -> Path:
    store_dir.mkdir(parents=True, exist_ok=True)
    fp = store_dir / "store.json"
    fp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return fp


def _backup(store_dir: Path, agent: str, src: Path) -> Path | None:
    if not src.is_file():
        return None
    bdir = store_dir / "backups" / agent
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{src.name}"
    shutil.copy2(src, dst)
    return dst


def _parse_agents(val: str | None) -> list[str] | None:
    if not val or val.strip().lower() == "all":
        return None
    return [x.strip().lower() for x in val.split(",") if x.strip()]


def _scan(home: Path, cwd: Path, selected: list[str] | None = None) -> dict[str, dict[str, Any]]:
    targets = _agent_targets(home, cwd)
    names = selected or list(targets.keys())
    out: dict[str, dict[str, Any]] = {}
    for name in names:
        if name not in targets:
            raise ValueError(f"Unknown agent '{name}'. Valid: {', '.join(targets)}")
        meta = targets[name]
        path: Path = meta["path"]
        exists = path.is_file()
        servers: dict[str, Any] = {}
        err: str | None = None
        if exists:
            if meta["fmt"] == "json":
                doc, err = _read_json(path)
                if doc is not None:
                    raw = doc.get(meta["key"], {})
                    if isinstance(raw, dict):
                        servers = raw
                    elif raw is not None:
                        err = f"Expected object under '{meta['key']}'."
            else:
                servers = _parse_codex_toml(path)
        out[name] = {
            "path": str(path), "format": meta["fmt"], "exists": exists,
            "writable": meta["fmt"] == "json", "error": err,
            "server_count": len(servers), "est_preload_tokens": len(servers) * _TOK_PER_SERVER,
            "servers": {k: {"transport": _transport(v), "config": _redact(v)} for k, v in servers.items()},
            "_raw": servers,
        }
    return out


def cmd_scan(args: argparse.Namespace) -> int:
    scanned = _scan(args.home, args.cwd, _parse_agents(args.agent))
    res = {k: {fk: fv for fk, fv in v.items() if fk != "_raw"} for k, v in scanned.items() if v["exists"] or args.all}
    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    if not res:
        print("No AI agent MCP configs detected. Pass --all to see checked paths.")
        return 0
    print(f"Detected {len(res)} AI agent MCP config(s):\n")
    for name, info in res.items():
        st = f"ERROR: {info['error']}" if info["error"] else (
            f"{info['server_count']} server(s) (~{info['est_preload_tokens']:,} preload tokens)" if info["exists"] else "not found"
        )
        print(f"  [{name:14s}] {st}\n                   {info['path']}")
        for sn, si in info["servers"].items():
            print(f"                     - {sn} ({si['transport']})")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    store = _load_store(args.store)
    imported = 0
    for info in _scan(args.home, args.cwd).values():
        if info["exists"] and not info["error"] and info["writable"]:
            for sn, cfg in info["_raw"].items():
                if sn not in store["registry"] or args.overwrite:
                    store["registry"][sn] = cfg
                    imported += 1
    store["profiles"].setdefault("lean", [])
    store["profiles"]["full"] = sorted(store["registry"])
    fp = _save_store(args.store, store)
    out = {"store_path": str(fp), "imported_servers": imported, "registry_total": len(store["registry"]),
           "profiles": {k: len(v) for k, v in store["profiles"].items()}}
    print(json.dumps(out, indent=2) if args.json else
          f"Initialized store at {fp}\n  Registry: {len(store['registry'])} server(s) ({imported} imported)\n"
          f"  Profiles: {', '.join(f'{k} ({len(v)})' for k, v in sorted(store['profiles'].items()))}")
    return 0


def cmd_profile(args: argparse.Namespace) -> int:
    store = _load_store(args.store)
    act = args.profile_action
    if act == "list":
        out = {k: {"servers": v, "est_preload_tokens": len(v) * _TOK_PER_SERVER} for k, v in sorted(store["profiles"].items())}
        if args.json:
            print(json.dumps(out, indent=2))
        else:
            for pn, pi in out.items():
                print(f"  {pn:14s} [{len(pi['servers']):2d}] ~{pi['est_preload_tokens']:,} tok | {', '.join(pi['servers']) or '(none)'}")
        return 0
    if act == "create":
        items = [s.strip() for s in (args.servers or "").split(",") if s.strip()]
        miss = [s for s in items if s not in store["registry"]]
        if miss and not args.allow_missing:
            sys.stderr.write(f"ERROR: Unknown server(s): {', '.join(miss)}. Run 'mcp-switch init' first or pass --allow-missing.\n")
            return 1
        store["profiles"][args.name] = sorted(dict.fromkeys(items))
        _save_store(args.store, store)
        print(f"Saved profile '{args.name}' ({len(store['profiles'][args.name])} server(s)).")
        return 0
    if args.name not in store["profiles"]:
        sys.stderr.write(f"ERROR: Profile '{args.name}' not found.\n")
        return 1
    if act == "delete":
        del store["profiles"][args.name]
        _save_store(args.store, store)
        print(f"Deleted profile '{args.name}'.")
        return 0
    print(json.dumps({"profile": args.name, "servers": {s: _redact(store["registry"].get(s, {})) for s in store["profiles"][args.name]}}, indent=2))
    return 0


def cmd_use(args: argparse.Namespace) -> int:
    store = _load_store(args.store)
    if args.profile not in store["profiles"]:
        sys.stderr.write(f"ERROR: Profile '{args.profile}' not found. Available: {', '.join(sorted(store['profiles']))}\n")
        return 1
    desired = {s: store["registry"][s] for s in store["profiles"][args.profile] if s in store["registry"]}
    agents = _parse_agents(args.agent)
    scanned = _scan(args.home, args.cwd, agents)
    targets = _agent_targets(args.home, args.cwd)
    changes: list[dict[str, Any]] = []

    for name, info in scanned.items():
        if not info["writable"]:
            if agents and name in agents:
                changes.append({"agent": name, "status": "skipped_readonly_toml", "path": info["path"]})
            continue
        if not info["exists"] and not args.create_missing:
            continue
        if info["error"]:
            changes.append({"agent": name, "status": "error", "error": info["error"], "path": info["path"]})
            continue
        path, key = Path(info["path"]), targets[name]["key"]
        doc = (_read_json(path)[0] or {}) if info["exists"] else {}
        old = set((doc.get(key) or {}).keys()) if isinstance(doc.get(key), dict) else set()
        new = set(desired)
        ch: dict[str, Any] = {"agent": name, "path": str(path), "added": sorted(new - old),
                              "removed": sorted(old - new), "kept": sorted(new & old), "dry_run": args.dry_run}
        if args.dry_run:
            ch["status"] = "dry_run"
        else:
            bkp = _backup(args.store, name, path)
            doc[key] = desired
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            ch["backup"], ch["status"] = (str(bkp) if bkp else None), "applied"
        changes.append(ch)

    if not changes:
        print("No existing writable agent configs matched. Pass --create-missing or --agent <name>.")
        return 0
    if args.json:
        print(json.dumps({"profile": args.profile, "changes": changes}, indent=2))
        return 0
    print(f"[{'DRY RUN' if args.dry_run else 'APPLIED'}] Profile '{args.profile}' ({len(desired)} server(s)):\n")
    for ch in changes:
        print(f"  {ch['agent']:14s} -> {ch['status']} ({ch['path']})")
        for sym, lbl, k in (("+", "added", "added"), ("-", "removed", "removed"), ("=", "kept", "kept")):
            if ch.get(k):
                print(f"    {sym} {lbl:7s}: {', '.join(ch[k])}")
        if ch.get("backup"):
            print(f"    backup   : {ch['backup']}")
    return 0


def cmd_rollback(args: argparse.Namespace) -> int:
    targets = _agent_targets(args.home, args.cwd)
    restored = []
    for name in (_parse_agents(args.agent) or list(targets)):
        bdir = args.store / "backups" / name
        files = sorted(bdir.iterdir(), reverse=True) if bdir.is_dir() else []
        if files:
            dst = targets[name]["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(files[0], dst)
            restored.append({"agent": name, "restored_from": str(files[0]), "target": str(dst)})
    if not restored:
        sys.stderr.write("ERROR: No backups found to restore.\n")
        return 1
    if args.json:
        print(json.dumps(restored, indent=2))
    else:
        for r in restored:
            print(f"Restored {r['agent']} -> {r['target']} (from {r['restored_from']})")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    findings: list[dict[str, str]] = []
    seen: dict[str, dict[str, str]] = {}
    for agent, info in _scan(args.home, args.cwd, _parse_agents(args.agent)).items():
        if not info["exists"]:
            continue
        if info["error"]:
            findings.append({"severity": "ERROR", "agent": agent, "issue": info["error"]})
            continue
        if info["server_count"] > _BLOAT_LIMIT:
            findings.append({"severity": "WARN", "agent": agent,
                             "issue": f"{info['server_count']} active MCP servers (~{info['est_preload_tokens']:,} preload tokens). Switch to a focused profile."})
        for sn, cfg in info["_raw"].items():
            if not isinstance(cfg, dict):
                findings.append({"severity": "ERROR", "agent": agent, "issue": f"Server '{sn}' config is not an object."})
                continue
            cmd, url = cfg.get("command"), cfg.get("url") or cfg.get("serverUrl")
            if cmd and not (Path(str(cmd)).is_file() or shutil.which(str(cmd))):
                findings.append({"severity": "ERROR", "agent": agent, "issue": f"Server '{sn}' command not found: {cmd}"})
            if url:
                u = str(url)
                if not re.match(r"^https?://", u, re.I):
                    findings.append({"severity": "ERROR", "agent": agent, "issue": f"Server '{sn}' has invalid URL: {u}"})
                elif u.rstrip("/").endswith("/sse"):
                    findings.append({"severity": "WARN", "agent": agent, "issue": f"Server '{sn}' uses legacy /sse URL ({u}); prefer Streamable HTTP."})
            if not cmd and not url:
                findings.append({"severity": "ERROR", "agent": agent, "issue": f"Server '{sn}' has neither 'command' nor 'url'."})
            for sp in _find_secrets(cfg):
                findings.append({"severity": "WARN", "agent": agent, "issue": f"Server '{sn}' contains plaintext secret at '{sp}'."})
            seen.setdefault(sn, {})[agent] = json.dumps(_redact(cfg), sort_keys=True)

    for sn, per_agent in seen.items():
        if len(set(per_agent.values())) > 1:
            findings.append({"severity": "INFO", "agent": ",".join(sorted(per_agent)), "issue": f"Server '{sn}' differs across agents."})

    if args.json:
        print(json.dumps({"findings": findings, "count": len(findings)}, indent=2))
        return 0
    if not findings:
        print("Doctor check passed: 0 issues found across all detected AI agent MCP configs.")
        return 0
    print(f"Doctor found {len(findings)} finding(s):\n")
    for f in findings:
        print(f"  [{f['severity']:5s}] ({f['agent']}) {f['issue']}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = _load_store(args.store)
    text = json.dumps(_redact(store) if args.redact else store, indent=2, sort_keys=True) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"Exported {'redacted ' if args.redact else ''}store to {args.output}")
    else:
        sys.stdout.write(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mcp-switch", description="Switch, sync, backup & audit MCP server profiles across AI agents.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--home", type=Path, default=Path.home())
    p.add_argument("--cwd", type=Path, default=Path.cwd())
    p.add_argument("--store", type=Path, default=None)
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan")
    s.add_argument("--agent", default="all")
    s.add_argument("--all", action="store_true")
    s.set_defaults(func=cmd_scan)

    i = sub.add_parser("init")
    i.add_argument("--overwrite", action="store_true")
    i.set_defaults(func=cmd_init)

    pr = sub.add_parser("profile")
    ps = pr.add_subparsers(dest="profile_action", required=True)
    ps.add_parser("list").set_defaults(func=cmd_profile)
    pc = ps.add_parser("create")
    pc.add_argument("name")
    pc.add_argument("--servers", default="")
    pc.add_argument("--allow-missing", action="store_true")
    pc.set_defaults(func=cmd_profile)
    for act in ("show", "delete"):
        pa = ps.add_parser(act)
        pa.add_argument("name")
        pa.set_defaults(func=cmd_profile)

    u = sub.add_parser("use")
    u.add_argument("profile")
    u.add_argument("--agent", default="all")
    u.add_argument("--dry-run", action="store_true")
    u.add_argument("--create-missing", action="store_true")
    u.set_defaults(func=cmd_use)

    rb = sub.add_parser("rollback")
    rb.add_argument("--agent", default="all")
    rb.set_defaults(func=cmd_rollback)

    d = sub.add_parser("doctor")
    d.add_argument("--agent", default="all")
    d.set_defaults(func=cmd_doctor)

    ex = sub.add_parser("export")
    ex.add_argument("--redact", action="store_true")
    ex.add_argument("--output", "-o", default=None)
    ex.set_defaults(func=cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.store is None:
        args.store = args.home / ".mcp-switch"
    try:
        return int(args.func(args))
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
