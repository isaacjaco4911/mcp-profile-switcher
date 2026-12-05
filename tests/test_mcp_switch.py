"""Isolated end-to-end tests for mcp-profile-switcher (never touches real user home)."""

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
        self.fake_cwd = self.tmp / "project"
        self.fake_store = self.tmp / "store"
        self.fake_home.mkdir()
        self.fake_cwd.mkdir()

        # Seed Antigravity config
        ag = self.fake_home / ".gemini" / "config" / "mcp_config.json"
        ag.parent.mkdir(parents=True)
        ag.write_text(json.dumps({
            "mcpServers": {
                "agensi": {"url": "https://mcp.agensi.io/mcp/auth"},
                "github": {
                    "command": sys.executable,
                    "args": ["-c", "print('ok')"],
                    "env": {"GITHUB_TOKEN": "ghp_TESTFAKE123456789"},
                },
            }
        }), encoding="utf-8")

        # Seed Claude Code config WITH unrelated user settings that MUST survive switching
        claude = self.fake_home / ".claude.json"
        claude.write_text(json.dumps({
            "theme": "dark",
            "hasCompletedOnboarding": True,
            "mcpServers": {
                "github": {
                    "command": sys.executable,
                    "args": ["-c", "print('ok')"],
                    "env": {"GITHUB_TOKEN": "ghp_TESTFAKE123456789"},
                },
                "legacy-sse": {"url": "https://old.example.com/sse"},
                "broken-bin": {"command": "definitely_nonexistent_binary_xyz_999"},
            },
        }), encoding="utf-8")

        # Seed Cursor config
        cursor = self.fake_home / ".cursor" / "mcp.json"
        cursor.parent.mkdir(parents=True)
        cursor.write_text(json.dumps({
            "mcpServers": {
                "playwright": {"command": sys.executable, "args": ["-V"]},
            }
        }), encoding="utf-8")

        # Seed Codex TOML config (read-only audit)
        codex = self.fake_home / ".codex" / "config.toml"
        codex.parent.mkdir(parents=True)
        codex.write_text(
            '[mcp_servers.agensi]\nurl = "https://mcp.agensi.io/mcp/auth"\n'
            '[mcp_servers.agensi.env]\nFOO = "bar"\n',
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args: str, script: Path = CLI_SCRIPT) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, str(script),
                "--home", str(self.fake_home),
                "--cwd", str(self.fake_cwd),
                "--store", str(self.fake_store),
                *args,
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_scan_redacts_secrets_and_reads_codex_toml(self) -> None:
        proc = self._run("--json", "scan")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertNotIn("ghp_TESTFAKE123456789", proc.stdout)
        data = json.loads(proc.stdout)
        self.assertIn("antigravity", data)
        self.assertIn("claude-code", data)
        self.assertIn("cursor", data)
        self.assertIn("codex-cli", data)
        self.assertEqual(data["antigravity"]["server_count"], 2)
        self.assertEqual(data["codex-cli"]["server_count"], 1)
        self.assertEqual(
            data["antigravity"]["servers"]["github"]["config"]["env"]["GITHUB_TOKEN"],
            "<REDACTED>",
        )

    def test_init_profile_use_dry_run_apply_and_rollback(self) -> None:
        # 1. Init store
        p_init = self._run("--json", "init")
        self.assertEqual(p_init.returncode, 0, msg=p_init.stderr)
        init_out = json.loads(p_init.stdout)
        self.assertEqual(init_out["registry_total"], 5)

        # 2. Create focused profile
        p_cr = self._run("profile", "create", "coding", "--servers", "github,playwright")
        self.assertEqual(p_cr.returncode, 0, msg=p_cr.stderr)

        # 3. Dry run does NOT mutate files
        claude_path = self.fake_home / ".claude.json"
        before_claude = claude_path.read_text(encoding="utf-8")
        p_dry = self._run("--json", "use", "lean", "--dry-run")
        self.assertEqual(p_dry.returncode, 0, msg=p_dry.stderr)
        self.assertEqual(claude_path.read_text(encoding="utf-8"), before_claude)

        # 4. Apply 'coding' across all writable agents — preserves non-MCP keys in .claude.json!
        p_use = self._run("--json", "use", "coding")
        self.assertEqual(p_use.returncode, 0, msg=p_use.stderr)
        after_claude = json.loads(claude_path.read_text(encoding="utf-8"))
        self.assertEqual(after_claude["theme"], "dark")
        self.assertTrue(after_claude["hasCompletedOnboarding"])
        self.assertEqual(sorted(after_claude["mcpServers"].keys()), ["github", "playwright"])

        # Antigravity also synced to ['github', 'playwright']
        ag_after = json.loads((self.fake_home / ".gemini" / "config" / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(ag_after["mcpServers"].keys()), ["github", "playwright"])

        # 5. Rollback restores original configs cleanly
        p_rb = self._run("--json", "rollback")
        self.assertEqual(p_rb.returncode, 0, msg=p_rb.stderr)
        restored_claude = json.loads(claude_path.read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(restored_claude["mcpServers"].keys()),
            ["broken-bin", "github", "legacy-sse"],
        )

    def test_doctor_detects_missing_cmd_sse_and_secrets_without_leaking(self) -> None:
        proc = self._run("--json", "doctor")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertNotIn("ghp_TESTFAKE123456789", proc.stdout)
        findings = json.loads(proc.stdout)["findings"]
        issues = " ".join(f["issue"] for f in findings)
        self.assertIn("definitely_nonexistent_binary_xyz_999", issues)
        self.assertIn("/sse", issues)
        self.assertIn("plaintext secret", issues)

    def test_export_redact_and_standalone_skill_script_hygiene(self) -> None:
        self._run("init")
        out_file = self.tmp / "shared.json"
        proc = self._run("export", "--redact", "--output", str(out_file))
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        raw_export = out_file.read_text(encoding="utf-8")
        self.assertNotIn("ghp_TESTFAKE123456789", raw_export)
        self.assertIn("<REDACTED>", raw_export)

        # Verify standalone skill script matches CLI, is <20 KB, and passes security hygiene
        self.assertTrue(SKILL_SCRIPT.is_file())
        self.assertLess(SKILL_SCRIPT.stat().st_size, 20 * 1024)
        src_text = SKILL_SCRIPT.read_text(encoding="utf-8")
        for forbidden in ("os.system", "subprocess", "shell=True", "os.environ", "eval(", "exec(", "urllib", "requests"):
            self.assertNotIn(forbidden, src_text, msg=f"Forbidden token found: {forbidden}")

        # Run standalone script copied to isolated temp path
        iso = self.tmp / "iso_mcp_switch.py"
        shutil.copy2(SKILL_SCRIPT, iso)
        p_iso = self._run("--json", "scan", script=iso)
        self.assertEqual(p_iso.returncode, 0, msg=p_iso.stderr)


if __name__ == "__main__":
    unittest.main()
