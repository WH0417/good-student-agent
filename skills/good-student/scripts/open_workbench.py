"""Open the learner's workbench from the checkout or an extracted Windows skill."""
import json
import os
from pathlib import Path
import subprocess
import sys


SCRIPTS = Path(__file__).resolve().parent
BUNDLED = (SCRIPTS / "good_student").is_dir()
PROJECT = SCRIPTS.parent if BUNDLED else SCRIPTS.parents[2]
sys.path.insert(0, str(SCRIPTS if BUNDLED else PROJECT))

from good_student.filepicker import PickerError, choose
from good_student.storage import atomic_json, file_lock


def course_directory(selection):
    folder = Path(selection).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f"找不到所选文件夹：{folder}")
    if folder.name.lower() == "data" or (folder / "courses").is_dir() or (folder / ".workbench").is_dir():
        return folder
    return folder / "data"


def select_data(selection, settings):
    if selection:
        return course_directory(selection)
    local = PROJECT / "data"
    if not BUNDLED:
        return local
    if settings.is_file():
        try:
            saved = json.loads(settings.read_text(encoding="utf-8"))["data_dir"]
            if isinstance(saved, str) and Path(saved).is_absolute() and Path(saved).is_dir():
                return Path(saved)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if (local / "courses").is_dir() or (local / ".workbench").is_dir():
        return local
    print("第一次打开，请选择保存课程的项目文件夹。已有课程请选择原项目或它的 data 文件夹。", flush=True)
    try:
        chosen = choose("workspace")
    except PickerError as exc:
        raise ValueError(f"{exc}。请把项目文件夹拖到「启动工作台.cmd」上打开。") from exc
    return course_directory(chosen[0]) if chosen else None


def project_python(workspace):
    for name in (".runtime", ".good-student-runtime"):
        python = workspace / name / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if python.is_file():
            return python
    return Path(sys.executable)


def open_desktop(data):
    workspace = data.parent
    with file_lock(data / ".workbench/desktop-setup.lock", timeout=600):
        python = project_python(workspace)
        check = ("from importlib.util import find_spec; import fastapi, uvicorn; "
                 "raise SystemExit(0 if all(find_spec(m) for m in "
                 "('rapidocr','onnxruntime','pypdfium2','PIL','olefile')) else 2)")
        ready = subprocess.run([str(python), "-B", "-c", check],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ready.returncode:
            print("正在准备工作台、PDF 与图片识别组件，请保持窗口打开。", flush=True)
            setup = subprocess.run([sys.executable, "-X", "utf8", "-B", str(SCRIPTS / "setup_workbench.py"),
                                    "--workspace", str(workspace)])
            if setup.returncode and ready.returncode != 2:
                raise ValueError("工作台组件安装失败。请检查上方的安装提示，处理后重新双击。")
            if setup.returncode:
                print("部分识别组件尚未就绪，将先打开已有课程。", flush=True)
            else:
                python = project_python(workspace)
    result = subprocess.run([str(python), "-X", "utf8", "-B", str(SCRIPTS / "workbench.py"),
                             "--data-dir", str(data), "open"], capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        try:
            error = json.loads(result.stderr)["error"]
        except (KeyError, ValueError, TypeError):
            error = result.stderr.strip() or "请检查项目里的 Python 运行环境。"
        raise ValueError(error)
    return json.loads(result.stdout)["data"]


def main():
    settings = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "GoodStudent/workspace.json"
    data = select_data(sys.argv[1] if len(sys.argv) > 1 else None, settings)
    if data is None:
        return
    opened = open_desktop(data)
    if BUNDLED:
        try:
            atomic_json(settings, {"data_dir": str(data)})
        except OSError:
            print("未能记住项目位置，下次可把项目文件夹拖到启动文件上。", file=sys.stderr)
    if not opened["browser_opened"]:
        print("请复制以下地址到本机浏览器打开工作台：", opened["url"], sep="\n")
        if sys.stdin.isatty():
            try:
                input("打开后按回车关闭此窗口。")
            except EOFError:
                pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        print(f"启动工作台遇到问题：{exc}", file=sys.stderr)
        sys.exit(1)
