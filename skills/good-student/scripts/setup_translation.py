"""Install the two public Argos 1.9 models in the workbench's local Python runtime."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import venv
import zipfile

from setup_media import runtime_python

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "good_student").is_dir() else HERE.parents[2]))
from good_student.study_translation import MODEL_ARCHIVES, MODEL_FILES, model_installed


def install_model(model_root, pair, checksum):
    stem = f"translate-{pair}-1_9"
    destination = model_root / pair
    marker = destination / "installed.sha256"
    if model_installed(destination, checksum):
        return
    model_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=model_root) as tmp:
        work = Path(tmp)
        archive = model_root.parent / f"{stem}.argosmodel"
        if not archive.exists():
            archive = work / f"{stem}.argosmodel"
            with urlopen(f"https://argos-net.com/v1/{stem}.argosmodel", timeout=120) as response, archive.open("wb") as output:
                shutil.copyfileobj(response, output)
        digest = hashlib.sha256()
        with archive.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != checksum:
            raise ValueError(f"Invalid {pair} model checksum")
        with zipfile.ZipFile(archive) as z:
            for name in MODEL_FILES:
                output = work / "model-files" / name
                output.parent.mkdir(parents=True, exist_ok=True)
                with z.open(f"{stem}/{name}") as source, output.open("wb") as stream:
                    shutil.copyfileobj(source, stream)
        destination.mkdir(exist_ok=True)
        for name in MODEL_FILES:
            final = destination / name
            final.parent.mkdir(parents=True, exist_ok=True)
            (work / "model-files" / name).replace(final)
        staged_marker = work / "installed.sha256"
        staged_marker.write_text(checksum, encoding="ascii")
        staged_marker.replace(marker)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    workspace = parser.parse_args().workspace.resolve()
    runtime = workspace / ".runtime"
    if not runtime_python(runtime).is_file():
        runtime = workspace / ".good-student-runtime"
    if not runtime.resolve().is_relative_to(workspace):
        parser.error("Runtime must be inside the chosen workspace")
    if not runtime_python(runtime).is_file():
        venv.EnvBuilder(with_pip=True).create(runtime)
    python = str(runtime_python(runtime))
    probe = subprocess.run([python, "-c", "import ctranslate2, sentencepiece"], capture_output=True)
    if probe.returncode:
        subprocess.run([python, "-m", "pip", "install", "--disable-pip-version-check",
                        "ctranslate2>=4.6,<5", "sentencepiece==0.2.1"], check=True)
    for pair, digest in MODEL_ARCHIVES.items():
        install_model(runtime / "models" / "study-translation", pair, digest)
    print("Offline Chinese and English translation is ready.")


if __name__ == "__main__":
    main()
