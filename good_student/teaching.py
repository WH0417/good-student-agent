"""Shared teaching instructions for tool-using and text-only agents."""

from pathlib import Path


def skill_path():
    root = Path(__file__).resolve().parents[1]
    source = root / 'skills/good-student/SKILL.md'
    if root.name == 'scripts' and not source.is_file():
        return root.parent / 'SKILL.md'
    return source


def teaching_prompt(*, example=True):
    # Resolve relative to our own code, never the course or a job's working directory.
    skill = skill_path()
    guide = skill.parent / 'references/teaching.md'
    if not skill.is_file() and not guide.is_file():
        # A library-only install does not include the workbench skill.
        return '用一个可推演的例子讲清决定结论的条件，核对资料依据，保留原题和原答案。'
    text = guide.read_text(encoding='utf-8')
    if not example:
        text = text.partition('\n## 写法示例')[0]
    return text.strip()
