"""Isolated end-to-end & regression tests for mcp-profile-switcher."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = ROOT / "src" / "mcp_profile_switcher" / "cli.py"
SKILL_SCRIPT = ROOT / "skills" / "mcp-profile-switcher" / "scripts" / "mcp_switch.py"


class TestMcpProfileSwitcher(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="mcp_switch_test_"))
        self.fake_home = self.tmp / "home"
        self.fake_cwd = self.tmp / "project_a"
        self.fake_store = self.tmp / "store"
        self.fake_home.mkdir()
        self.fake_cwd.mkdir()

        # Antigravity config
        ag = self.fake_home / ".gemini" / "config" / "mcp_config.json"
        ag.parent.mkdir(parents=True)
        ag.write_text(json.dumps({
            "mcpServers": {
                "agensi": {"url": "https://mcp.agensi.io/mcp/auth"},
                "github": {
                    "command": sys.executable,
                    "args": ["-c", "print('ok')", "--token=SECRET_ARG_EQ", "--api-key", "SECRET_ARG_NEXT"],
                    "env": {"GITHUB_TOKEN": "ghp_TESTFAKE123456789"},
                },
            }
        }), encoding="utf-8")

        # Claude Code config with unrelated settings + query-secret SSE URL + broken binary
        claude = self.fake_home / ".claude.json"
        claude.write_text(json.dumps({
            "theme": "dark",
            "hasCompletedOnboarding": True,
            "mcpServers": {
                "github": {
                    "command": sys.executable,
                    "args": ["-c", "print('ok')", "--token=SECRET_ARG_EQ", "--api-key", "SECRET_ARG_NEXT"],
                    "env": {"GITHUB_TOKEN": "ghp_TESTFAKE123456789"},
                },
                "legacy-sse": {"url": "https://old.example.com/sse?token=SECRET_QS_999&mode=1"},
                "broken-bin": {"command": "definitely_nonexistent_binary_xyz_999"},
            },
        }), encoding="utf-8")

        # Cursor config (same server name 'github' with DIFFERENT args to test dry-run 'updated')
        cursor = self.fake_home / ".cursor" / "mcp.json"
        cursor.parent.mkdir(parents=True)
        cursor.write_text(json.dumps({
            "mcpServers": {
                "github": {"command": sys.executable, "args": ["-c", "print('cursor-only')"]},
                "playwright": {"command": sys.executable, "args": ["-V", "[ready]", "[single-bracket]", "single-arg", "C:\\"]},
            }
        }), encoding="utf-8")

        # Codex TOML config with inline comments + multiline args containing ']', single quotes & escaped backslash
        codex = self.fake_home / ".codex" / "config.toml"
        codex.parent.mkdir(parents=True)
        exe_esc = sys.executable.replace("\\", "\\\\")
        codex.write_text(
            '[mcp_servers.agensi] # inline comment on header\n'
            'url = "https://mcp.agensi.io/mcp/auth"\n\n'
            '[mcp_servers.playwright] # matches cursor exactly with brackets, single quotes & escapes\n'
            f'command = "{exe_esc}"\n'
            'args = [\n'
            '  "-V", # trailing comma & comment\n'
            '  "[ready]",\n'
            "  '[single-bracket]',\n"
            "  'single-arg',\n"
            '  "C:\\\\",\n'
            ']\n',
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(
        self, *args: str, script: Path = CLI_SCRIPT, cwd: Path | None = None, env_extra: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        import os
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [
                sys.executable, str(script),
                "--home", str(self.fake_home),
                "--cwd", str(cwd or self.fake_cwd),
                "--store", str(self.fake_store),
                *args,
            ],
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )

    def test_scan_redacts_all_secret_forms_and_parses_toml_comments(self) -> None:
        proc = self._run("--json", "scan")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        for secret in ("ghp_TESTFAKE123456789", "SECRET_ARG_EQ", "SECRET_ARG_NEXT", "SECRET_QS_999"):
            self.assertNotIn(secret, proc.stdout)
        data = json.loads(proc.stdout)
        # Codex inline-comment headers parsed cleanly (2 servers, not skipped)
        self.assertEqual(data["codex-cli"]["server_count"], 2)
        self.assertIn("agensi", data["codex-cli"]["servers"])
        self.assertIn("playwright", data["codex-cli"]["servers"])
        # Query-string secret redacted
        self.assertIn("token=<REDACTED>", data["claude-code"]["servers"]["legacy-sse"]["config"]["url"])

    def test_dry_run_distinguishes_updated_vs_unchanged_and_rapid_backups_never_overwrite(self) -> None:
        self._run("init")
        self._run("profile", "create", "coding", "--servers", "github,playwright")

        # Dry run on cursor must show 'github' as UPDATED (different args!) and 'playwright' as UNCHANGED
        p_dry = self._run("--json", "use", "coding", "--agent", "cursor", "--dry-run")
        self.assertEqual(p_dry.returncode, 0, msg=p_dry.stderr)
        ch = json.loads(p_dry.stdout)["changes"][0]
        self.assertEqual(ch["updated"], ["github"])
        self.assertEqual(ch["unchanged"], ["playwright"])

        # Rapid back-to-back switches in the same second produce distinct backups
        p1 = self._run("--json", "use", "coding", "--agent", "cursor")
        p2 = self._run("--json", "use", "lean", "--agent", "cursor")
        self.assertEqual(p1.returncode, 0)
        self.assertEqual(p2.returncode, 0)
        b1 = json.loads(p1.stdout)["changes"][0]["backup"]
        b2 = json.loads(p2.stdout)["changes"][0]["backup"]
        self.assertNotEqual(b1, b2)
        self.assertTrue(Path(b1).is_file())
        self.assertTrue(Path(b2).is_file())

    def test_project_rollback_isolated_per_project_directory(self) -> None:
        proj_a = self.tmp / "proj_a"
        proj_b = self.tmp / "proj_b"
        proj_a.mkdir()
        proj_b.mkdir()
        (proj_a / ".mcp.json").write_text(json.dumps({"mcpServers": {"alpha": {"url": "https://a.example.com/mcp"}}}), encoding="utf-8")
        (proj_b / ".mcp.json").write_text(json.dumps({"mcpServers": {"beta": {"url": "https://b.example.com/mcp"}}}), encoding="utf-8")

        self._run("init", cwd=proj_a)
        self._run("use", "lean", "--agent", "project", cwd=proj_a)

        # Rollback from proj_b must NOT restore proj_a's backup into proj_b!
        p_rb_b = self._run("rollback", "--agent", "project", cwd=proj_b)
        self.assertNotEqual(p_rb_b.returncode, 0)
        b_doc = json.loads((proj_b / ".mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(list(b_doc["mcpServers"].keys()), ["beta"])

        # Rollback from proj_a restores alpha cleanly
        p_rb_a = self._run("rollback", "--agent", "project", cwd=proj_a)
        self.assertEqual(p_rb_a.returncode, 0, msg=p_rb_a.stderr)
        a_doc = json.loads((proj_a / ".mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(list(a_doc["mcpServers"].keys()), ["alpha"])

    def test_doctor_exit_code_sse_with_query_no_secret_leak_and_no_toml_false_drift(self) -> None:
        proc = self._run("--json", "doctor")
        # Must exit non-zero because broken-bin is an ERROR!
        self.assertEqual(proc.returncode, 1)
        for secret in ("ghp_TESTFAKE123456789", "SECRET_ARG_EQ", "SECRET_ARG_NEXT", "SECRET_QS_999"):
            self.assertNotIn(secret, proc.stdout)
        findings = json.loads(proc.stdout)["findings"]
        issues = " ".join(f["issue"] for f in findings)
        self.assertIn("definitely_nonexistent_binary_xyz_999", issues)
        self.assertIn("legacy /sse URL", issues)
        self.assertIn("token=<REDACTED>", issues)
        # Playwright matches between cursor & codex -> must NOT trigger false drift!
        self.assertNotIn("Server 'playwright' differs", issues)

    def test_use_returns_nonzero_when_any_agent_has_invalid_json(self) -> None:
        self._run("init")
        (self.fake_home / ".cursor" / "mcp.json").write_text("{broken json", encoding="utf-8")
        proc = self._run("--json", "use", "lean")
        self.assertEqual(proc.returncode, 1)

    def test_unicode_stdout_cp1252_safe_and_export_redact_and_hygiene(self) -> None:
        # Server name with CJK character under cp1252 must not crash scan
        ag = self.fake_home / ".gemini" / "config" / "mcp_config.json"
        doc = json.loads(ag.read_text(encoding="utf-8"))
        doc["mcpServers"]["server_字"] = {"url": "https://u.example.com/mcp"}
        ag.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

        p_scan = self._run("scan", env_extra={"PYTHONIOENCODING": "cp1252"})
        self.assertEqual(p_scan.returncode, 0, msg=p_scan.stderr)
        p_scan_json = self._run("--json", "scan", env_extra={"PYTHONIOENCODING": "cp1252"})
        self.assertEqual(p_scan_json.returncode, 0, msg=p_scan_json.stderr)
        self.assertIn("server_字", json.loads(p_scan_json.stdout)["antigravity"]["servers"])

        # Export --redact strips ALL secret forms
        self._run("init")
        out_file = self.tmp / "shared.json"
        p_exp = self._run("export", "--redact", "--output", str(out_file))
        self.assertEqual(p_exp.returncode, 0, msg=p_exp.stderr)
        raw_exp = out_file.read_text(encoding="utf-8")
        for secret in ("ghp_TESTFAKE123456789", "SECRET_ARG_EQ", "SECRET_ARG_NEXT", "SECRET_QS_999"):
            self.assertNotIn(secret, raw_exp)

        # Standalone skill script < 20 KB and zero network/shell imports
        self.assertTrue(SKILL_SCRIPT.is_file())
        self.assertLess(SKILL_SCRIPT.stat().st_size, 20 * 1024)
        src_text = SKILL_SCRIPT.read_text(encoding="utf-8")
        for forbidden in ("os.system", "subprocess", "shell=True", "eval(", "exec(", "urllib", "requests"):
            self.assertNotIn(forbidden, src_text, msg=f"Forbidden token found: {forbidden}")


if __name__ == "__main__":
    unittest.main()
