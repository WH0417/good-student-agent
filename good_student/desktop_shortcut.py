"""Keep the Windows desktop entry pointed at the current workbench and course data."""
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from .storage import atomic_json, file_lock


NAME = "好学生工作台"


def _assets():
    root = Path(__file__).resolve().parents[1]
    launcher = root / "启动工作台.cmd"
    if root.name == "scripts" and (root.parent / "SKILL.md").is_file():
        launcher = root.parent / "启动工作台.cmd"  # Extracted package has scripts/good_student.
    return launcher, root / "web/good-student.ico"


def _desktop_directory():
    # CSIDL_DESKTOPDIRECTORY follows the user's redirected Desktop (including OneDrive).
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) != 0 or not buf.value:
        raise OSError("无法读取 Windows 桌面位置")
    return Path(buf.value)


_SAVE_LINK = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$shell = New-Object -ComObject WScript.Shell
$names = @(
    $env:GS_LINK_OLD_NAME
    $env:GS_LINK_NAME
    foreach ($n in 2..100) { $env:GS_LINK_NAME + ' (' + $n + ')' }
) | Where-Object { $_ } | Select-Object -Unique
foreach ($name in $names) {
    $path = Join-Path $env:GS_LINK_DESKTOP ($name + '.lnk')
    $exists = Test-Path -LiteralPath $path
    if ($exists -and -not (Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    $link = $shell.CreateShortcut($path)
    if ($exists) {
        $ours = $link.TargetPath -eq $env:GS_LINK_TARGET -and
                (-not $link.Arguments -or $link.Arguments -eq $env:GS_LINK_ARGS)
        $moved = $name -eq $env:GS_LINK_OLD_NAME -and $link.TargetPath -eq $env:GS_LINK_OLD_TARGET -and
                 ($env:GS_LINK_HAS_OLD_ARGS -ne '1' -or $link.Arguments -eq [string]$env:GS_LINK_OLD_ARGS)
        if (-not ($ours -or $moved)) { continue }
    }
    $link.TargetPath = $env:GS_LINK_TARGET
    $link.Arguments = $env:GS_LINK_ARGS
    $link.WorkingDirectory = Split-Path -Parent $env:GS_LINK_TARGET
    $link.IconLocation = $env:GS_LINK_ICON + ',0'
    $link.Description = $env:GS_LINK_NAME
    $link.Save()
    $status = if ($exists) { 'updated' } else { 'created' }
    [Console]::WriteLine((@{status=$status; name=$name} | ConvertTo-Json -Compress))
    exit 0
}
exit 1
"""


def _saved_entry(marker):
    try:
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if (isinstance(saved, dict) and isinstance(saved.get("name"), str)
                and re.fullmatch(re.escape(NAME) + r"(?: \(\d+\))?", saved["name"])
                and isinstance(saved.get("target"), str) and Path(saved["target"]).is_absolute()):
            return saved
    except (FileNotFoundError, ValueError):
        pass
    return {}


def ensure_desktop_shortcut(data_dir, *, build_id=None, force=False):
    if sys.platform != "win32":
        return None
    try:
        profile = Path(os.environ["LOCALAPPDATA"]) / "GoodStudent"
        marker = profile / "desktop-shortcut.json"
        with file_lock(profile / "desktop-shortcut.lock", timeout=12):
            saved = _saved_entry(marker)
            desktop = _desktop_directory()
            launcher, icon = _assets()
            if not desktop.is_dir() or not launcher.is_file() or not icon.is_file():
                raise OSError("缺少桌面目录、启动文件或图标")
            data = Path(data_dir).resolve()
            # Pin the actual data directory when the skill lives outside the course project.
            args = "" if data == launcher.parent / "data" else f'"{data}"'
            desired = {"target": str(launcher), "icon": str(icon), "arguments": args,
                       "build_id": build_id if build_id is not None else saved.get("build_id")}
            if saved and not force:
                if not (desktop / (saved["name"] + ".lnk")).exists():
                    return None  # Respect a learner's removal until they explicitly request a shortcut.
                if all(key in saved and saved[key] == value for key, value in desired.items()):
                    return None
            powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            result = subprocess.run(
                [str(powershell), "-NoProfile", "-NonInteractive", "-Command", _SAVE_LINK],
                env={**os.environ, "GS_LINK_DESKTOP": str(desktop), "GS_LINK_TARGET": str(launcher),
                     "GS_LINK_ICON": str(icon), "GS_LINK_ARGS": args, "GS_LINK_NAME": NAME,
                     "GS_LINK_OLD_NAME": saved.get("name", ""), "GS_LINK_OLD_TARGET": saved.get("target", ""),
                     "GS_LINK_OLD_ARGS": saved.get("arguments", ""),
                     "GS_LINK_HAS_OLD_ARGS": "1" if "arguments" in saved else "0"},
                capture_output=True, timeout=10, check=True, encoding="utf-8",
                creationflags=subprocess.CREATE_NO_WINDOW)
            notice = json.loads(result.stdout)
            atomic_json(marker, {**desired, "name": notice["name"]})
            # Ask Explorer to refresh just this icon after updating an older shortcut.
            link_path = ctypes.c_wchar_p(str(desktop / (notice["name"] + ".lnk")))
            ctypes.windll.shell32.SHChangeNotify(0x2000, 0x0005, link_path, None)
            return notice
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        return {"status": "failed", "name": NAME}
