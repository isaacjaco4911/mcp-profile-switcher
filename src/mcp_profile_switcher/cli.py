#!/usr/bin/env python3
"""mcp-profile-switcher: Multi-agent MCP profile switcher, backup & doctor (<20 KB)."""
from __future__ import annotations

import argparse, hashlib, json, os, platform, re, shutil, sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import tomllib
except ImportError:
    tomllib = None  # type: ignore[assignment]

__version__ = "0.1.1"
_SK = re.compile(r"(key|token|secret|pass|pwd|auth|bearer|cookie|cred)", re.I)
_SV = re.compile(r"^(sk-|pk_|ghp_|gho_|xox[bap]-|AIza|eyJ|AKIA|glpat-|Bearer\s+\S+)")
_AEQ = re.compile(r"^(--?[a-z0-9_-]*(?:key|token|secret|pass|pwd|auth|cred)[a-z0-9_-]*=)(.+)$", re.I)
_AFL = re.compile(r"^--?[a-z0-9_-]*(?:key|token|secret|pass|pwd|auth|cred)[a-z0-9_-]*$", re.I)
_BLOAT, _TOK = 6, 750


def _targets(home: Path, cwd: Path, hs: bool = False):
    o = platform.system().lower()
    if o == "windows":
        ad = None if hs else os.getenv("APPDATA")
        cd = (Path(ad) if ad else home / "AppData/Roaming") / "Claude/claude_desktop_config.json"
    elif o == "darwin":
        cd = home / "Library/Application Support/Claude/claude_desktop_config.json"
    else:
        cd = home / ".config/Claude/claude_desktop_config.json"
    j, m = "json", "mcpServers"
    return {
        "antigravity": (home / ".gemini/config/mcp_config.json", j, m),
        "claude-code": (home / ".claude.json", j, m),
        "claude-desktop": (cd, j, m),
        "cursor": (home / ".cursor/mcp.json", j, m),
        "windsurf": (home / ".codeium/windsurf/mcp_config.json", j, m),
        "gemini-cli": (home / ".gemini/settings.json", j, m),
        "codex-cli": (home / ".codex/config.toml", "toml", "mcp_servers"),
        "project": (cwd / ".mcp.json", j, m),
    }


def _read_json(p: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not p.is_file():
        return None, None
    raw = p.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {}, None
    try:
        d = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, f"Invalid JSON at line {e.lineno}, col {e.colno}: {e.msg}"
    return (d, None) if isinstance(d, dict) else (None, "Config root must be a JSON object.")


def _strip_comment(line: str) -> str:
    q = ""
    for i, c in enumerate(line):
        if c in "\"'" and (i == 0 or line[i - 1] != "\\"):
            q = "" if q == c else (q or c)
        elif c == "#" and not q:
            return line[:i].strip()
    return line.strip()


def _parse_toml(p: Path):
    raw = p.read_text(encoding="utf-8-sig")
    if tomllib is not None:
        try:
            doc = tomllib.loads(raw)
        except Exception as e:
            return {}, f"Invalid TOML: {e}"
        ms = doc.get("mcp_servers", {})
        return ({k: v for k, v in ms.items() if isinstance(v, dict)}, None) if isinstance(ms, dict) else ({}, "Expected table under 'mcp_servers'.")
    srvs, cur, env = {}, None, False
    for rl in raw.splitlines():
        s = _strip_comment(rl)
        if not s:
            continue
        m = re.match(r"^\[mcp_servers\.([A-Za-z0-9_\-]+|\"[^\"]+\"|'[^']+')(\.env)?\]$", s)
        if m:
            cur, env = m.group(1).strip("\"'"), bool(m.group(2))
            srvs.setdefault(cur, {})
            if env:
                srvs[cur].setdefault("env", {})
        elif s.startswith("["):
            cur, env = None, False
        elif cur and "=" in s:
            k, v = (x.strip() for x in s.split("=", 1))
            k = k.strip("\"'")
            try:
                pv = json.loads(v) if v[:1] in '"[' else v.strip("'")
            except Exception:
                pv = v.strip("\"'")
            if env:
                srvs[cur]["env"][k] = str(pv)
            elif k in ("command", "url", "args"):
                srvs[cur][k] = pv
    return srvs, None


def _transport(c: Any) -> str:
    return ("http" if c.get("url") or c.get("serverUrl") else ("stdio" if c.get("command") else "unknown")) if isinstance(c, dict) else "unknown"


def _redact_s(s: str) -> str:
    st = s.strip()
    if _SV.match(st):
        return "<REDACTED>"
    m = _AEQ.match(st)
    if m:
        return f"{m.group(1)}<REDACTED>"
    if "?" in s and re.match(r"^https?://", st, re.I):
        base, qs = s.split("?", 1)
        qs, frag = (qs.split("#", 1)[0], "#" + qs.split("#", 1)[1]) if "#" in qs else (qs, "")
        ps = [f"{p.split('=', 1)[0]}=<REDACTED>" if ("=" in p and (_SK.search(p.split("=", 1)[0]) or _SV.match(p.split("=", 1)[1].strip()))) else p for p in qs.split("&")]
        return f"{base}?{'&'.join(ps)}{frag}"
    return s


def _redact_walk(obj: Any, hits: list[str] | None = None, pfx: str = "") -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            p = f"{pfx}.{k}" if pfx else str(k)
            if isinstance(v, str) and v.strip() and not v.strip().startswith(("${", "<")) and (_SK.search(str(k)) or _SV.match(v.strip()) or _redact_s(v) != v):
                if hits is not None:
                    hits.append(p)
                out[k] = "<REDACTED>" if (_SK.search(str(k)) or _SV.match(v.strip())) else _redact_s(v)
            else:
                out[k] = _redact_walk(v, hits, p)
        return out
    if isinstance(obj, list):
        out_l, nxt = [], False
        for i, x in enumerate(obj):
            p = f"{pfx}[{i}]"
            if isinstance(x, str):
                st = x.strip()
                if nxt and st and not st.startswith(("${", "<")):
                    if hits is not None:
                        hits.append(p)
                    out_l.append("<REDACTED>")
                    nxt = False
                else:
                    r = _redact_s(x)
                    if r != x and hits is not None:
                        hits.append(p)
                    out_l.append(r)
                    nxt = bool(_AFL.match(st))
            else:
                nxt = False
                out_l.append(_redact_walk(x, hits, p))
        return out_l
    return _redact_s(obj) if isinstance(obj, str) else obj


def _bkp_key(agent: str, cwd: Path) -> str:
    return f"project_{hashlib.sha256(str(cwd.resolve()).lower().encode()).hexdigest()[:10]}" if agent == "project" else agent


def _backup(store: Path, agent: str, cwd: Path, src: Path) -> Path | None:
    if not src.is_file():
        return None
    bd = store / "backups" / _bkp_key(agent, cwd)
    bd.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    dst, seq = bd / f"{ts}_{src.name}", 1
    while dst.exists():
        dst, seq = bd / f"{ts}_{seq}_{src.name}", seq + 1
    shutil.copy2(src, dst)
    return dst


def _store(d: Path, write_data: dict[str, Any] | None = None) -> Any:
    fp = d / "store.json"
    if write_data is not None:
        d.mkdir(parents=True, exist_ok=True)
        fp.write_text(json.dumps(write_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return fp
    if not fp.is_file():
        return {"version": 1, "registry": {}, "profiles": {"lean": []}}
    data, err = _read_json(fp)
    if err or data is None:
        raise ValueError(f"Corrupted store {fp}: {err}")
    data.setdefault("registry", {})
    data.setdefault("profiles", {"lean": []})
    return data


def _pa(v: str | None) -> list[str] | None:
    return None if (not v or v.strip().lower() == "all") else [x.strip().lower() for x in v.split(",") if x.strip()]


def _scan(home: Path, cwd: Path, hs: bool, sel: list[str] | None = None) -> dict[str, dict[str, Any]]:
    tgts = _targets(home, cwd, hs)
    out: dict[str, dict[str, Any]] = {}
    for name in (sel or list(tgts)):
        if name not in tgts:
            raise ValueError(f"Unknown agent '{name}'. Valid: {', '.join(tgts)}")
        path, fmt, key = tgts[name]
        ex, srvs, err = path.is_file(), {}, None
        if ex:
            if fmt == "json":
                doc, err = _read_json(path)
                if doc is not None:
                    raw = doc.get(key, {})
                    srvs = raw if isinstance(raw, dict) else {}
                    if raw is not None and not isinstance(raw, dict):
                        err = f"Expected object under '{key}'."
            else:
                srvs, err = _parse_toml(path)
        out[name] = {
            "path": str(path), "format": fmt, "exists": ex, "writable": fmt == "json", "error": err,
            "server_count": len(srvs), "est_preload_tokens": len(srvs) * _TOK,
            "servers": {k: {"transport": _transport(v), "config": _redact_walk(v)} for k, v in srvs.items()},
            "_raw": srvs,
        }
    return out


def cmd_scan(a) -> int:
    sc = _scan(a.home, a.cwd, a._hs, _pa(a.agent))
    res = {k: {fk: fv for fk, fv in v.items() if fk != "_raw"} for k, v in sc.items() if v["exists"] or a.all}
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    if not res:
        print("No AI agent MCP configs detected. Pass --all to see paths.")
        return 0
    print(f"Detected {len(res)} AI agent MCP config(s):\n")
    for n, info in res.items():
        st = f"ERROR: {info['error']}" if info["error"] else (f"{info['server_count']} server(s) (~{info['est_preload_tokens']:,} tok)" if info["exists"] else "not found")
        print(f"  [{n:14s}] {st}\n                   {info['path']}")
        for sn, si in info["servers"].items():
            print(f"                     - {sn} ({si['transport']})")
    return 0


def cmd_init(a) -> int:
    st, imp = _store(a.store), 0
    for info in _scan(a.home, a.cwd, a._hs).values():
        if info["exists"] and not info["error"] and info["writable"]:
            for sn, cfg in info["_raw"].items():
                if sn not in st["registry"] or a.overwrite:
                    st["registry"][sn], imp = cfg, imp + 1
    st["profiles"].setdefault("lean", [])
    st["profiles"]["full"] = sorted(st["registry"])
    fp = _store(a.store, st)
    out = {"store_path": str(fp), "imported_servers": imp, "registry_total": len(st["registry"]), "profiles": {k: len(v) for k, v in st["profiles"].items()}}
    print(json.dumps(out, indent=2) if a.json else f"Initialized {fp}\n  Registry: {len(st['registry'])} ({imp} imported)\n  Profiles: {', '.join(f'{k}({len(v)})' for k, v in sorted(st['profiles'].items()))}")
    return 0


def cmd_profile(a) -> int:
    st, act = _store(a.store), a.profile_action
    if act == "list":
        out = {k: {"servers": v, "est_preload_tokens": len(v) * _TOK} for k, v in sorted(st["profiles"].items())}
        print(json.dumps(out, indent=2) if a.json else "\n".join(f"  {pn:14s} [{len(pi['servers']):2d}] ~{pi['est_preload_tokens']:,} tok | {', '.join(pi['servers']) or '(none)'}" for pn, pi in out.items()))
        return 0
    if act == "create":
        items = [s.strip() for s in (a.servers or "").split(",") if s.strip()]
        miss = [s for s in items if s not in st["registry"]]
        if miss and not a.allow_missing:
            sys.stderr.write(f"ERROR: Unknown server(s): {', '.join(miss)}. Run init or --allow-missing.\n")
            return 1
        st["profiles"][a.name] = sorted(dict.fromkeys(items))
        _store(a.store, st)
        print(f"Saved profile '{a.name}' ({len(st['profiles'][a.name])} server(s)).")
        return 0
    if a.name not in st["profiles"]:
        sys.stderr.write(f"ERROR: Profile '{a.name}' not found.\n")
        return 1
    if act == "delete":
        del st["profiles"][a.name]
        _store(a.store, st)
        print(f"Deleted profile '{a.name}'.")
        return 0
    print(json.dumps({"profile": a.name, "servers": {s: _redact_walk(st["registry"].get(s, {})) for s in st["profiles"][a.name]}}, indent=2))
    return 0


def cmd_use(a) -> int:
    st = _store(a.store)
    if a.profile not in st["profiles"]:
        sys.stderr.write(f"ERROR: Profile '{a.profile}' not found. Available: {', '.join(sorted(st['profiles']))}\n")
        return 1
    want = {s: st["registry"][s] for s in st["profiles"][a.profile] if s in st["registry"]}
    ag = _pa(a.agent)
    sc, tgts = _scan(a.home, a.cwd, a._hs, ag), _targets(a.home, a.cwd, a._hs)
    chs, had_err = [], False
    for name, info in sc.items():
        if not info["writable"]:
            if ag and name in ag:
                chs.append({"agent": name, "status": "skipped_readonly_toml", "path": info["path"]})
            continue
        if not info["exists"] and not a.create_missing:
            continue
        if info["error"]:
            had_err = True
            chs.append({"agent": name, "status": "error", "error": info["error"], "path": info["path"]})
            continue
        path, _, key = tgts[name]
        doc = (_read_json(path)[0] or {}) if info["exists"] else {}
        om = doc.get(key) if isinstance(doc.get(key), dict) else {}
        oset, nset = set(om), set(want)
        common = sorted(oset & nset)
        upd, unc = [s for s in common if om.get(s) != want.get(s)], [s for s in common if om.get(s) == want.get(s)]
        ch = {"agent": name, "path": str(path), "added": sorted(nset - oset), "removed": sorted(oset - nset), "updated": upd, "unchanged": unc, "kept": unc, "dry_run": a.dry_run}
        if a.dry_run:
            ch["status"] = "dry_run"
        else:
            bkp = _backup(a.store, name, a.cwd, path)
            doc[key] = want
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            ch["backup"], ch["status"] = (str(bkp) if bkp else None), "applied"
        chs.append(ch)
    if not chs:
        print("No writable agent configs matched. Pass --create-missing or --agent <name>.")
        return 0
    if a.json:
        print(json.dumps({"profile": a.profile, "changes": chs}, indent=2))
        return 1 if had_err else 0
    print(f"[{'DRY RUN' if a.dry_run else 'APPLIED'}] Profile '{a.profile}' ({len(want)} server(s)):\n")
    for ch in chs:
        print(f"  {ch['agent']:14s} -> {ch['status']} ({ch['path']})")
        if ch.get("error"):
            print(f"    ! error    : {ch['error']}")
        for sym, lbl in (("+", "added"), ("~", "updated"), ("-", "removed"), ("=", "unchanged")):
            if ch.get(lbl):
                print(f"    {sym} {lbl:9s}: {', '.join(ch[lbl])}")
        if ch.get("backup"):
            print(f"    backup     : {ch['backup']}")
    return 1 if had_err else 0


def cmd_rollback(a) -> int:
    tgts, res = _targets(a.home, a.cwd, a._hs), []
    for name in (_pa(a.agent) or list(tgts)):
        bd = a.store / "backups" / _bkp_key(name, a.cwd)
        fs = sorted(bd.iterdir(), reverse=True) if bd.is_dir() else []
        if fs:
            dst = tgts[name][0]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fs[0], dst)
            res.append({"agent": name, "restored_from": str(fs[0]), "target": str(dst)})
    if not res:
        sys.stderr.write("ERROR: No backups found to restore.\n")
        return 1
    print(json.dumps(res, indent=2) if a.json else "\n".join(f"Restored {r['agent']} -> {r['target']} (from {r['restored_from']})" for r in res))
    return 0


def cmd_doctor(a) -> int:
    fs, seen = [], {}
    for ag, info in _scan(a.home, a.cwd, a._hs, _pa(a.agent)).items():
        if not info["exists"]:
            continue
        if info["error"]:
            fs.append({"severity": "ERROR", "agent": ag, "issue": info["error"]})
            continue
        if info["server_count"] > _BLOAT:
            fs.append({"severity": "WARN", "agent": ag, "issue": f"{info['server_count']} active MCP servers (~{info['est_preload_tokens']:,} tok)."})
        for sn, cfg in info["_raw"].items():
            if not isinstance(cfg, dict):
                fs.append({"severity": "ERROR", "agent": ag, "issue": f"Server '{sn}' config is not an object."})
                continue
            cmd, url = cfg.get("command"), cfg.get("url") or cfg.get("serverUrl")
            if cmd and not (Path(str(cmd)).is_file() or shutil.which(str(cmd))):
                fs.append({"severity": "ERROR", "agent": ag, "issue": f"Server '{sn}' command not found: {cmd}"})
            if url:
                u, us = str(url), _redact_s(str(url))
                up = u.split("#", 1)[0].split("?", 1)[0].rstrip("/").lower()
                if not re.match(r"^https?://", u, re.I):
                    fs.append({"severity": "ERROR", "agent": ag, "issue": f"Server '{sn}' invalid URL: {us}"})
                elif up.endswith("/sse"):
                    fs.append({"severity": "WARN", "agent": ag, "issue": f"Server '{sn}' legacy /sse URL ({us}); prefer Streamable HTTP."})
            if not cmd and not url:
                fs.append({"severity": "ERROR", "agent": ag, "issue": f"Server '{sn}' has neither 'command' nor 'url'."})
            sec_hits: list[str] = []
            rc = _redact_walk(cfg, sec_hits)
            for sp in sec_hits:
                fs.append({"severity": "WARN", "agent": ag, "issue": f"Server '{sn}' plaintext secret at '{sp}'."})
            seen.setdefault(sn, {})[ag] = json.dumps(rc, sort_keys=True)
    for sn, pa in seen.items():
        if len(set(pa.values())) > 1:
            fs.append({"severity": "INFO", "agent": ",".join(sorted(pa)), "issue": f"Server '{sn}' differs across agents."})
    err = any(f["severity"] == "ERROR" for f in fs)
    if a.json:
        print(json.dumps({"findings": fs, "count": len(fs)}, indent=2))
    elif not fs:
        print("Doctor check passed: 0 issues found.")
    else:
        print(f"Doctor found {len(fs)} finding(s):\n" + "\n".join(f"  [{f['severity']:5s}] ({f['agent']}) {f['issue']}" for f in fs))
    return 1 if err else 0


def cmd_export(a) -> int:
    st = _store(a.store)
    txt = json.dumps(_redact_walk(st) if a.redact else st, indent=2, sort_keys=True) + "\n"
    if a.output:
        Path(a.output).write_text(txt, encoding="utf-8")
        print(f"Exported {'redacted ' if a.redact else ''}store to {a.output}")
    else:
        sys.stdout.write(txt)
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="mcp-switch", description="Switch, sync, backup & audit MCP profiles.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    for fl, kw in (("--home", {"type": Path}), ("--cwd", {"type": Path, "default": Path.cwd()}), ("--store", {"type": Path}), ("--json", {"action": "store_true"})):
        p.add_argument(fl, **kw)
    sub = p.add_subparsers(dest="cmd", required=True)
    for n, fn, opts in (
        ("scan", cmd_scan, [("--agent", {"default": "all"}), ("--all", {"action": "store_true"})]),
        ("init", cmd_init, [("--overwrite", {"action": "store_true"})]),
        ("use", cmd_use, [("profile", {}), ("--agent", {"default": "all"}), ("--dry-run", {"action": "store_true"}), ("--create-missing", {"action": "store_true"})]),
        ("rollback", cmd_rollback, [("--agent", {"default": "all"})]),
        ("doctor", cmd_doctor, [("--agent", {"default": "all"})]),
        ("export", cmd_export, [("--redact", {"action": "store_true"}), ("--output", {"default": None})]),
    ):
        sp = sub.add_parser(n)
        for fl, kw in opts:
            sp.add_argument(fl, **kw)
        sp.set_defaults(func=fn)
    ps = sub.add_parser("profile").add_subparsers(dest="profile_action", required=True)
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
    return p


def main(argv=None) -> int:
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            try:
                st.reconfigure(errors="replace")
            except Exception:
                pass
    a = build_parser().parse_args(argv)
    a._hs, a.home = a.home is not None, a.home or Path.home()
    a.store = a.store or (a.home / ".mcp-switch")
    try:
        return int(a.func(a))
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
