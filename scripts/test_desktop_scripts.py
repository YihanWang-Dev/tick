"""Windows launcher/shortcut smoke tests; no dependency installation or GUI launch.

Run: python -m unittest discover -s scripts -p test_desktop_scripts.py -v
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe")
SYNC = "uv sync --frozen --extra desktop"
CLR_PROBE = 'uv run --no-sync python -c import clr'
RUN = "uv run --no-sync python -m app.desktop"


@unittest.skipUnless(os.name == "nt" and POWERSHELL, "requires Windows PowerShell and COM")
class DesktopScriptsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "TSP space 中文 & test"
        self.root.mkdir()
        # Windows shortcut COM expands 8.3 paths (e.g. ADMINI~1) to long names.
        self.root = self.root.resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "calls.log"
        (self.root / "backend/app").mkdir(parents=True)
        (self.root / "backend/app/desktop.py").touch()
        (self.root / "frontend").mkdir()
        self.desktop = self.root / "shortcuts"
        self.desktop.mkdir()
        for name in ("start-desktop.ps1", "create-desktop-shortcut.ps1"):
            shutil.copy2(REPO / name, self.root / name)
        self.env = dict(os.environ, PATH=str(self.bin), TSP_TEST_LOG=str(self.log))
        for name in ("uv", "pnpm"):
            # Mock commands still expose native-style LASTEXITCODE to the caller.
            (self.bin / f"{name}.ps1").write_text(
                f"Add-Content -LiteralPath $env:TSP_TEST_LOG -Value ('{name} ' + ($args -join ' '))\n"
                "if ($args[0] -eq 'build' -and $env:TSP_TEST_LOG_TMP) {\n"
                "  [IO.File]::WriteAllText($env:TSP_TEST_LOG_TMP, $env:TMP)\n"
                "}\n"
                "if ($args[0] -eq 'build' -and $env:TSP_TEST_FLAKY_BUILD) {\n"
                "  if (-not (Test-Path -LiteralPath $env:TSP_TEST_FLAKY_BUILD)) {\n"
                "    New-Item -ItemType File -Path $env:TSP_TEST_FLAKY_BUILD | Out-Null\n"
                "    $global:LASTEXITCODE = 1; return\n"
                "  }\n"
                "}\n"
                f"if ($args[0] -eq 'run' -and $env:TSP_TEST_LOG_VENV) {{\n"
                "  [IO.File]::WriteAllText($env:TSP_TEST_LOG_VENV, [string]$env:UV_PROJECT_ENVIRONMENT)\n"
                "}\n"
                "if (($args -join ' ') -match 'import clr' -and $env:TSP_TEST_NO_CLR_ONCE) {\n"
                "  if (-not (Test-Path -LiteralPath $env:TSP_TEST_NO_CLR_ONCE)) {\n"
                "    New-Item -ItemType File -Path $env:TSP_TEST_NO_CLR_ONCE | Out-Null\n"
                "    $global:LASTEXITCODE = 1; return\n"
                "  }\n"
                "}\n"
                f"if ($env:TSP_TEST_FAIL -eq ('{name} ' + $args[0])) {{ $global:LASTEXITCODE = 7; return }}\n"
                "if ($args[0] -eq 'build' -and -not $env:TSP_TEST_NO_OUTPUT) {\n"
                "  New-Item -ItemType Directory -Path dist -Force | Out-Null\n"
                "  Set-Content -Path dist/index.html -Value 'test'\n"
                "}\n"
                "$global:LASTEXITCODE = 0\n",
                encoding="ascii",
            )

    def run_script(self, name, *args, success=True):
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(self.root / name), *args],
            cwd=self.desktop, env=self.env, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
        return result

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def built_frontend(self):
        (self.root / "frontend/dist").mkdir()
        (self.root / "frontend/dist/index.html").touch()

    def test_first_launch_builds_then_starts_desktop(self):
        venv_log = self.root / "venv.log"
        self.env["TSP_TEST_LOG_VENV"] = str(venv_log)
        self.run_script("start-desktop.ps1")
        self.assertEqual(self.calls(), [
            "pnpm install --frozen-lockfile", "pnpm build",
            SYNC, CLR_PROBE, RUN,
        ])
        # .NET loads normally here, so the repository venv is kept.
        self.assertEqual(venv_log.read_text(encoding="utf-8").strip(), "")

    def test_existing_build_skips_pnpm(self):
        self.built_frontend()
        (self.bin / "pnpm.ps1").unlink()
        self.run_script("start-desktop.ps1")
        self.assertEqual(self.calls(), [SYNC, CLR_PROBE, RUN])

    def test_rebuild_flag(self):
        self.built_frontend()
        self.run_script("start-desktop.ps1", "-Rebuild")
        self.assertEqual(self.calls()[0], "pnpm install --frozen-lockfile")

    def test_transient_build_failure_is_retried_once(self):
        self.env["TSP_TEST_FLAKY_BUILD"] = str(self.root / "first-build-failed")
        self.run_script("start-desktop.ps1")
        self.assertEqual(self.calls(), [
            "pnpm install --frozen-lockfile", "pnpm build", "pnpm build",
            SYNC, CLR_PROBE, RUN,
        ])

    def test_blocked_clr_uses_out_of_tree_venv(self):
        # Windows can mark a folder as Internet zone, which makes clr-loader fail.
        self.env["TSP_TEST_NO_CLR_ONCE"] = str(self.root / "clr-blocked-once")
        self.env["LOCALAPPDATA"] = str(self.root / "localappdata")
        venv_log = self.root / "venv.log"
        self.env["TSP_TEST_LOG_VENV"] = str(venv_log)
        self.built_frontend()
        (self.bin / "pnpm.ps1").unlink()
        self.run_script("start-desktop.ps1")
        self.assertEqual(self.calls(), [SYNC, CLR_PROBE, SYNC, CLR_PROBE, RUN])
        self.assertEqual(Path(venv_log.read_text(encoding="utf-8").strip()),
                         self.root / "localappdata/tick-desktop/venv")

    def test_build_uses_project_temp_directory(self):
        tmp_log = self.root / "build-tmp.log"
        self.env["TSP_TEST_LOG_TMP"] = str(tmp_log)
        self.run_script("start-desktop.ps1")
        recorded = tmp_log.read_text(encoding="utf-8").strip()
        self.assertEqual(Path(recorded),
                         self.root / "frontend/node_modules/.cache/tsp-build-temp")

    def test_command_failures_stop_pipeline(self):
        install = "pnpm install --frozen-lockfile"
        expected = {
            "pnpm install": [install],
            # 构建失败会先重试一次，仍失败才中止。
            "pnpm build": [install, "pnpm build", "pnpm build"],
            "uv sync": [install, "pnpm build", SYNC],
            # .NET 探测失败会先换到仓库外环境，仍然失败才中止。
            "uv run": [install, "pnpm build", SYNC, CLR_PROBE, SYNC, CLR_PROBE],
        }
        for command, calls in expected.items():
            with self.subTest(command=command):
                if self.log.exists():
                    self.log.unlink()
                self.env["TSP_TEST_FAIL"] = command
                self.run_script("start-desktop.ps1", "-Rebuild", success=False)
                self.assertEqual(self.calls(), calls)

    def test_missing_tools(self):
        for tool in ("uv", "pnpm"):
            with self.subTest(tool=tool):
                path = self.bin / f"{tool}.ps1"
                content = path.read_text()
                path.unlink()
                try:
                    self.run_script("start-desktop.ps1", success=False)
                    self.assertEqual(self.calls(), [])
                finally:
                    path.write_text(content)

    def test_build_without_output_does_not_start_backend(self):
        self.env["TSP_TEST_NO_OUTPUT"] = "1"
        self.run_script("start-desktop.ps1", success=False)
        self.assertEqual(len(self.calls()), 2)

    def test_missing_entry_point(self):
        (self.root / "backend/app/desktop.py").unlink()
        self.run_script("start-desktop.ps1", success=False)
        self.assertEqual(self.calls(), [])

    def test_shortcut_properties_and_overwrite_guard(self):
        args = ("-DesktopDirectory", str(self.desktop))
        self.run_script("create-desktop-shortcut.ps1", *args)
        link = self.desktop / "TSP Desktop.lnk"
        self.assertTrue(link.is_file())
        # Inspect the real Windows shortcut without starting its target.
        inspect = self.root / "inspect.ps1"
        inspect.write_text(
            "param($Path)\n"
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)\n"
            "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)\n"
            "@{target=$s.TargetPath; arguments=$s.Arguments; cwd=$s.WorkingDirectory} | ConvertTo-Json\n",
            encoding="ascii",
        )
        result = self.run_script("inspect.ps1", str(link))
        properties = json.loads(result.stdout.decode("utf-8-sig"))
        self.assertTrue(properties["target"].lower().endswith("powershell.exe"))
        self.assertEqual(properties["cwd"], str(self.root))
        self.assertEqual(properties["arguments"],
                         '-NoProfile -NoExit -ExecutionPolicy Bypass -File '
                         f'"{self.root / "start-desktop.ps1"}"')
        before = link.read_bytes()
        self.run_script("create-desktop-shortcut.ps1", *args, success=False)
        self.assertEqual(link.read_bytes(), before)
        self.run_script("create-desktop-shortcut.ps1", *args, "-Force")

    def test_shortcut_missing_target_or_destination(self):
        self.run_script("create-desktop-shortcut.ps1", "-DesktopDirectory",
                        str(self.desktop / "missing"), success=False)
        (self.root / "start-desktop.ps1").unlink()
        self.run_script("create-desktop-shortcut.ps1", "-DesktopDirectory",
                        str(self.desktop), success=False)
        self.assertEqual(list(self.desktop.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
