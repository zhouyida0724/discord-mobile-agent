import plistlib
import stat
import subprocess
import tempfile
import unittest
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class StartupFilesTests(unittest.TestCase):
    def test_startup_scripts_and_launchagent_template_exist(self):
        scripts = [
            ROOT / "scripts" / "bootstrap.sh",
            ROOT / "scripts" / "check-deploy.sh",
            ROOT / "scripts" / "install-service.sh",
            ROOT / "scripts" / "run.sh",
            ROOT / "scripts" / "start.sh",
            ROOT / "scripts" / "stop.sh",
            ROOT / "scripts" / "status.sh",
        ]
        for script in scripts:
            with self.subTest(script=script.name):
                self.assertTrue(script.exists())
                mode = script.stat().st_mode
                self.assertTrue(mode & stat.S_IXUSR, f"{script} must be user-executable")
                text = script.read_text(encoding="utf-8")
                self.assertIn("set -euo pipefail", text)

        for script_name in ("start.sh", "stop.sh", "status.sh"):
            with self.subTest(process_matcher=script_name):
                text = (ROOT / "scripts" / script_name).read_text(encoding="utf-8")
                self.assertIn("[Pp]ython.*-m discord_mobile_agent", text)

        plist_path = ROOT / "launchd" / "ai.discord-mobile-agent.plist"
        self.assertTrue(plist_path.exists())
        plist_text = plist_path.read_text(encoding="utf-8")
        self.assertNotIn(str(Path.home()), plist_text)
        self.assertIn("__APP_HOME__", plist_text)
        with plist_path.open("rb") as handle:
            plist = plistlib.load(handle)

        self.assertEqual(plist["Label"], "ai.discord-mobile-agent")
        self.assertEqual(plist["WorkingDirectory"], "__APP_HOME__")
        self.assertEqual(plist["ProgramArguments"], ["__APP_HOME__/scripts/run.sh"])
        self.assertTrue(plist["KeepAlive"])
        self.assertIn("PATH", plist["EnvironmentVariables"])
        self.assertEqual(
            plist["StandardOutPath"],
            "__APP_HOME__/var/launchd.out.log",
        )
        self.assertEqual(
            plist["StandardErrorPath"],
            "__APP_HOME__/var/launchd.err.log",
        )

        systemd_path = ROOT / "systemd" / "discord-mobile-agent.service"
        self.assertTrue(systemd_path.exists())
        systemd_text = systemd_path.read_text(encoding="utf-8")
        self.assertIn("__APP_HOME__", systemd_text)
        self.assertNotIn(str(Path.home()), systemd_text)
        self.assertIn("ExecStart=__APP_HOME__/scripts/run.sh", systemd_text)

    def test_check_deploy_rejects_placeholder_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.json"
            config_path.write_text(
                json.dumps(
                    {
                        "discord_token": "PASTE_DISCORD_BOT_TOKEN_HERE",
                        "allowed_user_ids": [123],
                        "codex_worker": {
                            "enabled": True,
                            "codex_path": "/bin/echo",
                            "cwd": tmp,
                        },
                    }
                ),
                encoding="utf-8",
            )
            config_path.chmod(0o600)
            result = subprocess.run(
                [
                    str(ROOT / "scripts" / "check-deploy.sh"),
                    "--config",
                    str(config_path),
                    "--skip-service",
                ],
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("discord_token is still placeholder", result.stdout)

    def test_check_deploy_accepts_safe_temp_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.json"
            config_path.write_text(
                json.dumps(
                    {
                        "discord_token": "TEST_PUBLIC_DEPLOY_CHECK_TOKEN",
                        "allowed_user_ids": [123],
                        "codex_worker": {
                            "enabled": True,
                            "codex_path": "/bin/echo",
                            "cwd": tmp,
                            "run_dir": str(Path(tmp) / "runs"),
                        },
                        "codex_commands": {
                            "enabled": True,
                            "project_roots": [tmp],
                        },
                    }
                ),
                encoding="utf-8",
            )
            config_path.chmod(0o600)
            result = subprocess.run(
                [
                    str(ROOT / "scripts" / "check-deploy.sh"),
                    "--config",
                    str(config_path),
                    "--skip-service",
                ],
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("deploy_check=ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
