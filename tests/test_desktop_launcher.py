"""Exercise the same Windows shortcut target a learner double-clicks."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
import venv
from zipfile import ZipFile

from good_student.service import StudentService
from tools.build_skill import build


PROJECT = Path(__file__).resolve().parents[1]
ENTRY = "启动工作台.cmd"

# Capture the normal browser launch in the temporary directory. Give the
# disposable server a graceful stop signal without touching other processes.
HOOK = """\
import os, sys, threading, time, webbrowser
from pathlib import Path
fixture = Path(os.environ['GOOD_STUDENT_TEST_FIXTURE'])
if Path(sys.argv[0]).name in ('workbench.py', 'student.py'):
    scripts = Path(sys.argv[0]).resolve().parent
    sys.path.insert(0, str(scripts if (scripts / 'good_student').is_dir() else scripts.parents[2]))
    from good_student import desktop_shortcut
    desktop_shortcut._desktop_directory = lambda: fixture / 'Desktop'
def capture(url, **kwargs):
    with (fixture / 'opened.txt').open('a', encoding='utf-8') as output:
        print(url, file=output)
    return not (fixture / 'no-browser').exists()
webbrowser.open = capture
if 'serve' in sys.argv:
    from uvicorn import Server
    original = Server.run
    def run(server, *args, **kwargs):
        def watch():
            until = time.monotonic() + 90
            while not (fixture / 'stop').exists() and time.monotonic() < until:
                time.sleep(0.05)
            server.should_exit = True
        threading.Thread(target=watch, daemon=True).start()
        return original(server, *args, **kwargs)
    Server.run = run
"""


@unittest.skipUnless(os.name == "nt", "Requires the Windows double-click launcher")
class DesktopLauncherTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(self.clean_directory, folder)
        self.temp = Path(folder.name).resolve()
        (self.temp / "Desktop").mkdir()
        self.project = self.temp / "源码 课程项目"
        self.project.mkdir()
        self.data = self.project / "data"
        self.course = StudentService(self.data).store.create("Linux 练习课", "pass")["course"]["id"]
        self.state = self.data / ".workbench"
        self.state.mkdir(exist_ok=True)
        defaults = {"course_id": self.course, "recording_paths": ["一段已选择的录音.m4a"]}
        (self.state / "defaults.json").write_text(json.dumps(defaults), encoding="utf-8")
        self.defaults = defaults
        (self.temp / "sitecustomize.py").write_text(HOOK, encoding="utf-8")
        sites = [entry for entry in sys.path if Path(entry).name in ("site-packages", "dist-packages")]
        self.env = {**os.environ, "LOCALAPPDATA": str(self.temp / "用户设置"),
                    "PYTHONPATH": os.pathsep.join([str(self.temp), *sites]),
                    "GOOD_STUDENT_TEST_FIXTURE": str(self.temp), "PIP_NO_INDEX": "1"}
        self.addCleanup(self.stop_service)

    @staticmethod
    def clean_directory(folder):
        # On Windows the venv's python.exe wrapper may still be exiting
        # after uvicorn has closed its socket and removed its state file.
        deadline = time.monotonic() + 5
        while True:
            try:
                folder.cleanup()
                return
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)

    def stop_service(self):
        (self.temp / "stop").touch()
        end = time.monotonic() + 8
        while (self.state / "server.json").is_file() and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse((self.state / "server.json").exists(), "Temporary workbench did not shut down")

    def double_click(self, launcher, *directories):
        self.assertNotIn(b"\n", launcher.read_bytes().replace(b"\r\n", b""),
                         "Windows cmd can misparse launcher labels with bare LF endings")
        command = " ".join(f'"{arg}"' for arg in (launcher, *directories))
        log = self.temp / "launcher-output.txt"
        with log.open("wb") as output_stream:
            result = subprocess.run(f'"{os.environ["COMSPEC"]}" /d /s /c "{command}"',
                                    cwd=self.temp, env=self.env, stdin=subprocess.DEVNULL,
                                    stdout=output_stream, stderr=subprocess.STDOUT, timeout=25)
        output = log.read_text(encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, re.sub(r"#token=[^\s&]+", "#token=[redacted]", output))
        opened = (self.temp / "opened.txt").read_text(encoding="utf-8").splitlines()
        record = json.loads((self.state / "server.json").read_text(encoding="utf-8"))
        if (self.temp / "no-browser").exists():
            self.assertIn(opened[-1], output)
        else:
            self.assertNotIn(record["token"], output)
        target = urlsplit(opened[-1])
        self.assertEqual((target.hostname, target.port), ("127.0.0.1", record["port"]))
        token = parse_qs(target.fragment)["token"][0]
        request = Request(record["url"] + "/api/defaults", headers={"X-Session-Token": token})
        with urlopen(request, timeout=5) as response:
            saved = json.load(response)["data"]
        for key, value in self.defaults.items():
            self.assertEqual(saved[key], value)
        return record["pid"], len(opened)

    def test_checkout_and_unpacked_skill_reopen_the_same_project(self):
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for name in ("good_student", "skills", "web"):
            shutil.copytree(PROJECT / name, self.project / name, ignore=ignore)
        for name in (ENTRY, "pyproject.toml"):
            shutil.copy2(PROJECT / name, self.project / name)
        # Use the current interpreter and the suite's installed dependencies,
        # without downloading packages or creating a system-level install.
        venv.EnvBuilder().create(self.project / ".runtime")
        first, count = self.double_click(self.project / ENTRY)
        self.assertEqual(count, 1)
        self.assertEqual(self.double_click(self.project / ENTRY), (first, 2))

        _, archive = build(self.temp / "归档")
        destination = self.temp / "解压的 技能包"
        with ZipFile(archive) as bundle:
            bundle.extractall(destination)
        install = destination / "good-student"
        venv.EnvBuilder().create(install / ".runtime")
        self.assertEqual(self.double_click(install / ENTRY, self.project), (first, 3))
        self.assertEqual(self.double_click(install / ENTRY), (first, 4))
        self.assertFalse((install / "data").exists())
        (self.temp / "no-browser").touch()
        self.assertEqual(self.double_click(install / ENTRY), (first, 5))
