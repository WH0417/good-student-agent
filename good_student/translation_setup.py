"""Prepare the optional offline translator for the current workbench."""
import importlib
import json
from pathlib import Path
import subprocess
import sys
from threading import Lock, Thread

from .storage import DataError


class LocalTranslationSetup:
    def __init__(self, workspace):
        prefix = Path(sys.prefix)
        # The skill launcher may reuse its project runtime for a separate data folder.
        self.workspace = prefix.parent if prefix.name in ('.runtime', '.good-student-runtime') else Path(workspace)
        root = Path(__file__).resolve().parents[1]
        self.script = root / 'skills/good-student/scripts/setup_translation.py'
        if not self.script.is_file():
            self.script = root / 'setup_translation.py'
        self.lock = Lock()
        self.running = False
        self.error = ''
        self.secondary = None

    def _secondary_python(self):
        from .study_translation import model_installed, MODEL_ARCHIVES
        suffix = 'Scripts/python.exe' if sys.platform == 'win32' else 'bin/python'
        for name in ('.runtime', '.good-student-runtime'):
            env = self.workspace / name
            python = env / suffix
            if not python.is_file() or env.resolve() == Path(sys.prefix).resolve():
                continue
            models = env / 'models/study-translation'
            if all(model_installed(models / pair, digest) for pair, digest in MODEL_ARCHIVES.items()):
                return python
        return None

    def _worker(self, python, statement, payload):
        # Installed app code is the only code argument; the study text travels on stdin.
        result = subprocess.run([str(python), '-X', 'utf8', '-B', '-c', statement],
                                cwd=Path(__file__).resolve().parents[1], input=json.dumps(payload),
                                capture_output=True, text=True, encoding='utf-8', timeout=300,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise DataError('Local translation worker failed. Please retry.')
        return json.loads(result.stdout)

    def _ready(self):
        from .study_translation import translation_status
        if translation_status()['ready']:
            return True
        python = self._secondary_python()
        if python and python != self.secondary:
            probe = 'import json; from good_student.study_translation import translation_status; print(json.dumps(translation_status()))'
            try:
                if self._worker(python, probe, {})['ready']:
                    self.secondary = python
            except (OSError, ValueError, subprocess.SubprocessError):
                return False
        return python is not None and self.secondary == python

    def status(self):
        with self.lock:
            if self.running:
                return {'status': 'preparing'}
            if self._ready():
                return {'status': 'ready'}
            return {'status': 'failed', 'message': self.error} if self.error else {'status': 'missing'}

    def prepare(self):
        with self.lock:
            if self.running:
                return {'status': 'preparing'}
            if self._ready():
                return {'status': 'ready'}
            self.running, self.error = True, ''
            Thread(target=self._install, daemon=True, name='study-translation-setup').start()
            return {'status': 'preparing'}

    def _install(self):
        error = ''
        try:
            completed = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(self.script),
                                        '--workspace', str(self.workspace)], timeout=1800,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if completed.returncode:
                detail = completed.stderr.decode('utf-8', errors='replace').casefold()
                if 'checksum' in detail:
                    error = 'The downloaded model failed its integrity check. Retry the download.'
                elif 'no space' in detail or 'disk full' in detail:
                    error = 'There is not enough disk space to install the translation models.'
                else:
                    error = 'Local model setup failed. Check your connection and available disk space, then retry.'
            else:
                importlib.invalidate_caches()
            if not error and not self._ready():
                error = 'Translation components are unavailable after setup.'
        except (subprocess.SubprocessError, OSError, ValueError):
            error = 'Local model setup failed. Check your connection and available disk space, then retry.'
        finally:
            with self.lock:
                self.running, self.error = False, error

    def translate(self, course, texts, target):
        from .study_translation import translate_texts, TranslationUnavailable
        try:
            return translate_texts(course, texts, target)
        except TranslationUnavailable:
            if not self._ready() or not self.secondary:
                raise
        worker = (
            'import json, sys; from pathlib import Path; from good_student.study_translation import translate_texts; '
            'course, texts, target = json.load(sys.stdin); '
            'print(json.dumps(translate_texts(Path(course), texts, target)))'
        )
        return self._worker(self.secondary, worker, [str(course), texts, target])
