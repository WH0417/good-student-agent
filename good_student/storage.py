"""Explicit course directories and a transactionally replaced JSON authority."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
import uuid


class DataError(ValueError):
    """An actionable input or saved-data error."""


class CourseDeleted(DataError):
    """The course is recoverable but unavailable to readers and workers."""


def resolved_path(value):
    """Normalize Windows' optional device prefix after resolving symlinks.

    Windows may return an extended-length spelling when another process holds
    a file. Comparing that spelling to its unprefixed parent is a false escape.
    """
    path = Path(value).expanduser().resolve()
    if os.name == "nt":
        text = str(path)
        if text.startswith("\\\\?\\UNC\\"):
            path = Path("\\\\" + text[8:])
        elif text.startswith("\\\\?\\") and re.match(r"[A-Za-z]:", text[4:]):
            path = Path(text[4:])
    return path


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def exam_exclusions_text(value):
    if not isinstance(value, str):
        raise DataError("不考范围应填写文字；留空可清除")
    return value.strip()


def score_settings(score_max=100, passing_score=60):
    try:
        maximum, target = float(score_max), float(passing_score)
    except (ValueError, TypeError):
        raise DataError("卷面满分和及格线必须是数值") from None
    if not math.isfinite(maximum) or not math.isfinite(target) or not 0 < target <= maximum:
        raise DataError("卷面满分必须大于零，及格线必须大于零且不超过满分")
    return maximum, target


def atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(6):
            try:
                os.replace(temp, path)
                break
            except PermissionError as exc:
                if os.name != 'nt' or getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                    raise
                time.sleep(0.025 * (attempt + 1))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


@contextmanager
def file_lock(path: Path, timeout=5):
    """OS-released lock: process termination does not leave a stale lock owner."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if path.stat().st_size == 0:
            stream.write(b"0")
            stream.flush()
        start = time.monotonic()
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() - start >= timeout:
                    raise DataError("该科目正在被其他操作更新，请稍后重试") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class Store:
    def __init__(self, root):
        self.root = resolved_path(root)
        self._headers = {}

    def _course_path(self, course_id):
        if not isinstance(course_id, str) or not re.fullmatch(r"course_[0-9a-f]{12}", course_id):
            raise DataError("无效课程编号，请使用 course-list 查看明确的课程编号")
        expected = self.root / "courses" / course_id
        target = resolved_path(expected)
        if target != expected:
            raise DataError("课程路径超出项目数据目录")
        return target

    def course_dir(self, course_id):
        directory = self._course_path(course_id)
        if (directory / ".deleted.json").exists():
            raise CourseDeleted("课程已删除，可从「已删除课程」恢复。")
        return directory

    def contained(self, course_id, relative):
        base = self.course_dir(course_id)
        path = resolved_path(base / relative)
        if not path.is_relative_to(base):
            raise DataError("资料路径超出课程目录")
        return path

    def read(self, course_id):
        return self._read_state(self.course_dir(course_id), course_id)

    def _read_state(self, directory, course_id):
        path = directory / "state.json"
        if not path.exists():
            raise DataError("课程不存在，不会回退到其他科目")
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DataError(f"课程记录无法读取，已保留原文件：{path}；{exc}") from exc
        if not isinstance(state, dict) or state.get("version") != 1:
            raise DataError("课程记录版本或所属课程异常，未自动清空记录")
        course = state.get("course")
        if not isinstance(course, dict) or course.get("id") != course_id:
            raise DataError("课程记录版本或所属课程异常，未自动清空记录")
        for key in ("sources", "lectures", "topics", "focus", "candidates", "questions", "progress", "question_views"):
            if not isinstance(state.get(key), dict):
                raise DataError(f"课程记录字段 {key} 损坏，已保留原文件")
        for key in ("attempts", "notes", "events"):
            if not isinstance(state.get(key), list):
                raise DataError(f"课程记录字段 {key} 损坏，已保留原文件")
        if not isinstance(state.get("revision"), int) or state["revision"] < 1:
            raise DataError("课程记录版本号损坏，已保留原文件")
        from .practice import restore_exam_choice
        for qid, question in state["questions"].items():
            if not isinstance(question, dict):
                raise DataError(f"题目记录 {qid} 损坏，已保留原文件")
            sid = question.get("source_id")
            source = state["sources"].get(sid) if isinstance(sid, str) else None
            if (question.get("origin") == "original" and isinstance(source, dict)
                    and source.get("kind") == "exam" and not question.get("exam_transcript")):
                restore_exam_choice(question)
        return state

    @contextmanager
    def transaction(self, course_id, *, commit_if=None):
        directory = self.course_dir(course_id)
        if not (directory / "state.json").exists():
            raise DataError("课程不存在")
        with file_lock(directory / ".write.lock"):
            state = self.read(course_id)
            yield state
            if commit_if is not None and not commit_if():
                return
            state["revision"] += 1
            state["updated_at"] = now()
            atomic_json(directory / "state.json", state)

    def create(self, name, mode=None, score_max=100, passing_score=60):
        if not str(name).strip():
            raise DataError("请提供课程名称")
        if mode not in (None, "high", "pass"):
            raise DataError("模式应为 high 或 pass")
        maximum, target = score_settings(score_max, passing_score)
        course_id = "course_" + uuid.uuid4().hex[:12]
        directory = self.course_dir(course_id)
        directory.mkdir(parents=True, exist_ok=False)
        state = {
            "version": 1, "revision": 1, "created_at": now(), "updated_at": now(),
            "course": {"id": course_id, "name": str(name).strip(), "mode": mode,
                       "score_max": maximum, "passing_score": target},
            "sources": {}, "lectures": {}, "topics": {}, "focus": {}, "candidates": {},
            "questions": {}, "attempts": [], "progress": {}, "notes": [],
            "question_views": {}, "events": [], "next_task": "导入课堂记录或课程资料",
        }
        atomic_json(directory / "state.json", state)
        return state

    def course_header(self, course_id):
        """Polling needs the course identity and revision, not its extracted lessons."""
        path = self.course_dir(course_id) / "state.json"
        try:
            info = path.stat()
        except OSError as exc:
            raise DataError(f"课程记录无法读取：{path}") from exc
        stamp = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
        cached = self._headers.get(course_id)
        if not cached or cached[0] != stamp:
            state = self.read(course_id)
            cached = stamp, {**state["course"], "revision": state["revision"]}
            self._headers[course_id] = cached
        return deepcopy(cached[1])

    def list_courses(self):
        directory = self.root / "courses"
        if not directory.exists():
            return []
        result = []
        for item in sorted(directory.iterdir()):
            if not item.is_dir() or not re.fullmatch(r"course_[0-9a-f]{12}", item.name):
                continue
            try:
                result.append(self.course_header(item.name))
            except CourseDeleted:
                continue
            except DataError as exc:
                result.append({"id": item.name, "error": str(exc)})
        return result

    def mark_deleted(self, course_id, name):
        """Caller holds intake, job, state and consent locks, in that order."""
        directory = self.course_dir(course_id)
        # The dialog must not confirm an earlier delete/restore cycle in the same second.
        record = {"id": course_id, "name": name, "deleted_at": datetime.now(timezone.utc).isoformat()}
        atomic_json(directory / ".deleted.json", record)
        self._headers.pop(course_id, None)
        return record

    def lifecycle_lock(self):
        # A course folder cannot be renamed on Windows with a lock open inside it.
        return file_lock(self.root / ".workbench/course-lifecycle.lock", timeout=15)

    def deletion_record(self, course_id):
        directory = self._course_path(course_id)
        pending = self.root / ".workbench" / f"purge-{course_id}.json"
        purging = pending.exists()
        path = pending if purging else directory / ".deleted.json"
        if not path.is_file() or path.is_symlink() or resolved_path(path) != path:
            raise DataError("未找到已删除的课程，请刷新列表。")
        item = json.loads(path.read_text(encoding="utf-8"))
        if not (isinstance(item, dict) and item.get("id") == course_id and
                all(isinstance(item.get(k), str) and item[k] for k in ("name", "deleted_at"))):
            raise DataError("删除记录异常，未清理课程。")
        record = {k: item[k] for k in ("id", "name", "deleted_at")}
        if purging:
            record["purging"] = True
        return record

    def deleted_courses(self):
        rows = []
        ids = {p.parent.name for p in (self.root / "courses").glob("course_*/.deleted.json")}
        ids.update(p.stem.removeprefix("purge-") for p in (self.root / ".workbench").glob("purge-course_*.json"))
        for cid in ids:
            try:
                rows.append(self.deletion_record(cid))
            except (OSError, ValueError):
                continue
        return sorted(rows, key=lambda item: item["deleted_at"], reverse=True)

    def restore_course(self, course_id):
        with self.lifecycle_lock():
            if self.deletion_record(course_id).get("purging"):
                raise DataError("课程正在彻底删除，无法恢复。")
            directory = self._course_path(course_id)
            with file_lock(directory / ".write.lock"):
                state = self._read_state(directory, course_id)
                (directory / ".deleted.json").unlink()
                self._headers.pop(course_id, None)
                return state["course"]
