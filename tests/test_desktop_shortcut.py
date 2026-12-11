"""Windows desktop shortcut creation and refresh, isolated from the user's real desktop."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from good_student import desktop_shortcut, workbench_cli
from tools.build_skill import build


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = "启动工作台.cmd"
NAME = "好学生工作台"


class ShortcutAssetsTest(unittest.TestCase):
    def test_other_platforms_skip_windows_shortcuts(self):
        with patch.object(sys, "platform", "linux"), patch.object(desktop_shortcut, "_desktop_directory") as desktop:
            self.assertIsNone(desktop_shortcut.ensure_desktop_shortcut(ROOT / "data"))
            desktop.assert_not_called()

    def test_the_bundle_contains_the_launcher_and_the_desktop_icon(self):
        icon = (ROOT / "web/good-student.ico").read_bytes()
        reserved, family, count = struct.unpack_from("<3H", icon)
        self.assertEqual((reserved, family), (0, 1))
        sizes = {icon[offset] or 256 for offset in range(6, 6 + 16 * count, 16)}
        self.assertTrue({16, 32, 48, 256}.issubset(sizes))
        self.assertEqual(desktop_shortcut._assets(), (ROOT / LAUNCHER, ROOT / "web/good-student.ico"))
        with TemporaryDirectory() as temp:
            _, archive = build(temp)
            with ZipFile(archive) as package:
                self.assertEqual(package.read("good-student/scripts/web/good-student.ico"), icon)
                self.assertIn("good-student/启动工作台.cmd", package.namelist())
                package.extractall(Path(temp) / "解压")
            root = (Path(temp) / "解压/good-student").resolve()
            result = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c",
                                     "import json; from good_student.desktop_shortcut import _assets; "
                                     "print(json.dumps(list(map(str, _assets()))))"],
                                    cwd=root / "scripts", capture_output=True, text=True, check=True)
            self.assertEqual(list(map(Path, json.loads(result.stdout))),
                             [root / LAUNCHER, root / "scripts/web/good-student.ico"])


@unittest.skipUnless(os.name == "nt", "The desktop shortcut is a Windows shell link")
class WindowsShortcutTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.desktop = self.root / "临时 桌面"
        self.desktop.mkdir()
        project = self.root / "本地 项目"
        project.mkdir()
        self.data = project / "data"
        self.data.mkdir()
        self.launcher = project / LAUNCHER
        self.icon = project / "good-student.ico"
        shutil.copyfile(ROOT / LAUNCHER, self.launcher)
        shutil.copyfile(ROOT / "web/good-student.ico", self.icon)
        self.link = self.desktop / (NAME + ".lnk")
        for override in (
            patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "配置")}),
            patch.object(desktop_shortcut, "_desktop_directory", return_value=self.desktop),
            patch.object(desktop_shortcut, "_assets", return_value=(self.launcher, self.icon)),
        ):
            override.start()
            self.addCleanup(override.stop)

    def shell_link(self, path, target=None):
        # Exercise Windows' actual .lnk representation. Pass all paths as data.
        script = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK_TEST_PATH)
if ($env:LINK_TEST_TARGET) {
    $link.TargetPath = $env:LINK_TEST_TARGET
    $link.WorkingDirectory = [IO.Path]::GetDirectoryName($env:LINK_TEST_TARGET)
    $link.Save()
}
@{ target = $link.TargetPath; icon = $link.IconLocation; arguments = $link.Arguments } | ConvertTo-Json -Compress
"""
        process = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                 env={**os.environ, "LINK_TEST_PATH": str(path),
                                      "LINK_TEST_TARGET": str(target) if target else ""},
                                 capture_output=True, encoding="utf-8-sig", check=True, timeout=12)
        return json.loads(process.stdout)

    def check_target_and_icon(self, path):
        self.assertTrue(path.is_file())
        props = self.shell_link(path)
        self.assertEqual(Path(props["target"]), self.launcher)
        self.assertEqual(Path(props["icon"].rsplit(",", 1)[0]), self.icon)

    def test_first_report_once_even_after_the_user_removes_the_link(self):
        first = desktop_shortcut.ensure_desktop_shortcut(self.data)
        self.assertEqual((first["status"], first["name"]), ("created", NAME))
        self.check_target_and_icon(self.link)
        self.assertIsNone(desktop_shortcut.ensure_desktop_shortcut(self.data))
        self.link.unlink()
        self.assertIsNone(desktop_shortcut.ensure_desktop_shortcut(self.data))
        self.assertFalse(any(self.desktop.iterdir()))

    def test_existing_workbench_link_receives_the_new_icon(self):
        self.shell_link(self.link, self.launcher)
        first = desktop_shortcut.ensure_desktop_shortcut(self.data)
        self.assertEqual(first["status"], "updated")
        self.check_target_and_icon(self.link)
        self.assertEqual(list(self.desktop.glob("*.lnk")), [self.link])
        self.assertIsNone(desktop_shortcut.ensure_desktop_shortcut(self.data))

    def test_refreshes_once_per_build_and_force_restores_deleted_link(self):
        ensure = desktop_shortcut.ensure_desktop_shortcut
        self.assertEqual(ensure(self.data, build_id="one")["status"], "created")
        self.assertEqual(ensure(self.data, build_id="two")["status"], "updated")
        self.assertIsNone(ensure(self.data, build_id="two"))
        self.assertEqual(ensure(self.data, build_id="two", force=True)["status"], "updated")
        self.link.unlink()
        self.assertIsNone(ensure(self.data, build_id="three"))
        self.assertEqual(ensure(self.data, build_id="three", force=True)["status"], "created")
        self.check_target_and_icon(self.link)
        self.assertIsNone(ensure(self.data, build_id="three"))

    def test_retargets_legacy_entry_while_old_install_is_still_present(self):
        installed = self.root / "另一份安装" / LAUNCHER
        installed.parent.mkdir()
        shutil.copyfile(self.launcher, installed)
        self.shell_link(self.link, installed)
        marker = Path(os.environ["LOCALAPPDATA"]) / "GoodStudent/desktop-shortcut.json"
        marker.parent.mkdir(parents=True)
        marker.write_text(json.dumps({"name": NAME, "target": str(installed)}), encoding="utf-8")
        external = self.root / "资料与进度"
        external.mkdir()
        notice = desktop_shortcut.ensure_desktop_shortcut(external, build_id="new")
        self.assertEqual(notice, {"status": "updated", "name": NAME})
        self.check_target_and_icon(self.link)
        self.assertEqual(self.shell_link(self.link)["arguments"], f'"{external}"')
        self.assertTrue(installed.exists())

    def test_same_name_used_by_another_application_is_preserved(self):
        other = self.root / "其他程序.cmd"
        other.write_bytes(b"@exit /b 0\r\n")
        self.shell_link(self.link, other)
        original = self.link.read_bytes()
        external = self.root / "其他课程 项目/data"
        external.mkdir(parents=True)
        created = desktop_shortcut.ensure_desktop_shortcut(external)
        self.assertEqual(created["status"], "created")
        self.assertNotEqual(created["name"], NAME)
        self.assertEqual(self.link.read_bytes(), original)
        alternative = self.desktop / (created["name"] + ".lnk")
        self.check_target_and_icon(alternative)
        self.assertEqual(self.shell_link(alternative)["arguments"], f'"{external}"')
        self.assertIsNone(desktop_shortcut.ensure_desktop_shortcut(external))
        # Keep the numbered entry when its original name becomes available again.
        self.link.unlink()
        updated = desktop_shortcut.ensure_desktop_shortcut(self.data)
        self.assertEqual(updated, {"status": "updated", "name": created["name"]})
        self.assertEqual(self.shell_link(alternative)["arguments"], "")
        self.assertFalse(self.link.exists())

    def test_unavailable_desktop_can_be_retried(self):
        with patch.object(desktop_shortcut, "_desktop_directory", side_effect=OSError("Unavailable")):
            failed = desktop_shortcut.ensure_desktop_shortcut(self.data)
        self.assertEqual(failed["status"], "failed")
        self.assertFalse(self.link.exists())
        self.assertEqual(desktop_shortcut.ensure_desktop_shortcut(self.data)["status"], "created")
        self.check_target_and_icon(self.link)

    def test_agent_open_returns_json_and_passes_the_first_notice_to_the_browser(self):
        folder = self.data / ".workbench"
        folder.mkdir()
        identity = sha256(str(self.data).encode()).hexdigest()[:24]
        record = {"pid": 12, "url": "http://127.0.0.1:9876", "port": 9876,
                  "token": "isolated-token", "identity": identity}
        (folder / "server.json").write_text(json.dumps(record), encoding="utf-8")
        health = json.dumps({"data": {"identity": identity}}).encode()
        with patch("good_student.workbench.urlopen", side_effect=lambda *a, **kw: BytesIO(health)), \
                patch("good_student.workbench.webbrowser.open", return_value=True) as opened:
            for first in (True, False):
                captured = StringIO()
                with redirect_stdout(captured):
                    code = workbench_cli.main(["--data-dir", str(self.data), "open"])
                self.assertEqual(code, 0)
                payload = json.loads(captured.getvalue())
                self.assertTrue(payload["ok"])
                data = payload["data"]
                self.assertEqual(data["url"], opened.call_args.args[0])
                fragment = parse_qs(urlsplit(data["url"]).fragment)
                self.assertEqual(fragment["token"], ["isolated-token"])
                if first:
                    self.assertEqual(data["desktop_shortcut"]["name"], NAME)
                    self.assertEqual(fragment["shortcut_name"], [NAME])
                    self.assertEqual(fragment["shortcut"], ["created"])
                else:
                    self.assertNotIn("desktop_shortcut", data)
                    self.assertNotIn("shortcut", fragment)
        self.assertEqual(opened.call_count, 2)
