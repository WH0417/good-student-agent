"""Good Student's model preferences. No changes to the host's Codex configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from . import agent_backends
from .storage import DataError, atomic_json, file_lock, resolved_path

_MODEL = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}')
_LEVELS = ('minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')
_PROFILES = ('organize', 'slides', 'analysis', 'fixed')
_DEFAULT = 'gpt-6.2-sol'


def catalogue():
    """Read only public CLI model names and supported reasoning levels."""
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    try:
        cache = json.loads((home / 'models_cache.json').read_text(encoding='utf-8-sig'))
    except (ValueError, OSError):
        cache = {}
    rows = cache.get('models') if isinstance(cache, dict) else None
    result = {}
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or row.get('visibility') != 'list':
            continue
        name = row.get('slug')
        levels = row.get('supported_reasoning_levels')
        if not isinstance(name, str) or not _MODEL.fullmatch(name) or not isinstance(levels, list):
            continue
        allowed = [value for value in _LEVELS if any(
            isinstance(item, dict) and item.get('effort') == value for item in levels)]
        if allowed:
            result[name] = allowed
    return result or {_DEFAULT: ['low', 'medium', 'high', 'xhigh', 'max', 'ultra']}


def defaults(models, framework='codex'):
    model = _DEFAULT if _DEFAULT in models else next(iter(models))
    levels = models[model]
    simple = 'low' if 'low' in levels else levels[0]
    deep_model = {'claude': 'opus', 'dsh': 'deepseek-v4-pro'}.get(framework, model)
    deep = 'high' if framework != 'codex' else ('ultra' if 'ultra' in levels else levels[-1])
    return {'framework': framework, 'mode': 'auto', 'profiles': {
        key: {'model': model if key == 'organize' else deep_model, 'effort': simple if key == 'organize' else deep}
        for key in _PROFILES}}


def _validate(config, models, framework):
    if (not isinstance(config, dict) or set(config) != {'mode', 'profiles', 'framework'}
            or config['framework'] != framework
            or config['mode'] not in ('auto', 'fixed')
            or not isinstance(config['profiles'], dict) or set(config['profiles']) != set(_PROFILES)):
        raise DataError('模型设置不完整，请重新选择。')
    for profile in config['profiles'].values():
        if (not isinstance(profile, dict) or set(profile) != {'model', 'effort'}
                or not isinstance(profile['model'], str)
                or profile['effort'] not in models.get(profile['model'], ())):
            raise DataError('模型或推理强度不可用，请在「模型与推理」重新选择。')
    return config


def _path(store):
    path = store.root / '.workbench/model-settings.json'
    if resolved_path(path) != path or path.is_symlink():
        raise DataError('工作台模型设置路径异常。')
    return path


def _read(store):
    path = _path(store)
    if not path.exists():
        return 'codex', {}
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise DataError('无法读取模型设置，请重新保存。') from exc
    if isinstance(saved, dict) and set(saved) == {'mode', 'profiles'}:
        return 'codex', {'codex': dict(saved, framework='codex')}
    if (not isinstance(saved, dict) or not isinstance(saved.get('active'), str)
            or saved['active'] not in agent_backends.LABELS or not isinstance(saved.get('presets'), dict)
            or saved['active'] not in saved['presets']):
        raise DataError('执行框架设置无效，请重新保存。')
    return saved['active'], saved['presets']


def active_framework(store):
    return _read(store)[0]


def _models(framework):
    return catalogue() if framework == 'codex' else agent_backends.MODELS[framework]


def load(store, models=None):
    framework, presets = _read(store)
    choices = models or _models(framework)
    if not presets:
        return defaults(choices, framework)
    return _validate(presets[framework], choices, framework)


def describe(store):
    from .runner import _find_codex_cli
    options = {}
    warning = ''
    try:
        active, presets = _read(store)
    except DataError as exc:
        active, presets, warning = 'codex', {}, str(exc)
    for framework, label in agent_backends.LABELS.items():
        models = _models(framework)
        default = defaults(models, framework)
        option = options[framework] = {
            'label': label, 'models': models, 'defaults': default,
            'installed': bool(_find_codex_cli() if framework == 'codex' else agent_backends.locate(framework))}
        try:
            option['settings'] = _validate(presets.get(framework, default), models, framework)
        except DataError as exc:
            option.update(settings=default, warning=str(exc))
    return {**options[active], 'warning': warning or options[active].get('warning'), 'frameworks': options}


def save(store, settings):
    framework = settings.get('framework', 'codex')
    if not isinstance(framework, str) or framework not in agent_backends.LABELS:
        raise DataError('未知的 Agent 框架。')
    models = _models(framework)
    config = _validate(dict(settings, framework=framework), models, framework)
    path = _path(store)
    with file_lock(path.with_suffix('.lock')):
        try:
            _, presets = _read(store)
        except DataError:
            presets = {}
        presets[framework] = config
        atomic_json(path, {'active': framework, 'presets': presets})
    return config


def choose(config, role):
    key = 'fixed' if config['mode'] == 'fixed' else role
    return {'role': role, 'framework': config.get('framework', 'codex'), **config['profiles'][key]}


def cli_options(selection):
    model, effort = selection['model'], selection['effort']
    if not _MODEL.fullmatch(model) or effort not in _LEVELS:
        raise DataError('模型参数无效。')
    return ['--model', model, '-c', 'model_reasoning_effort=' + json.dumps(effort)]


def role(job):
    if job['kind'] == 'slide_explain':
        return 'slides'
    if job['kind'] == 'question':
        settings = job.get('settings') or {}
        text = job.get('request') or ''
        if (not any(settings.get(key) for key in ('question_id', 'code_id', 'comparison_action'))
                and re.search(r'摘要|提纲|归类|分类|列目录|整理目录|提取标题|简单总结|summari[sz]e|outline|categorize', text, re.I)
                and not re.search(r'题|解析|证明|推导|代码|计算|讲解|推演|比较|对比|答案|解法|解答|评分|复核|'
                                  r'explain|solve|answer|quiz|question|proof|compare|code',
                                  re.sub('标题|主题', '', text), re.I)):
            return 'organize'
    # Full chapters also contain worked examples, answer keys and practice explanations.
    return 'analysis'


def plan_separately(store, job, config):
    if (job['kind'] != 'build' or job.get('package_id') or config['mode'] == 'fixed'
            or config['profiles']['organize'] == config['profiles']['analysis']):
        return False
    settings = job.get('settings') or {}
    if any(settings.get(k) for k in ('classroom_enabled', 'exam_source_ids', 'exam_exclusions')):
        return False
    # Never hand the easy planner a mixed exam, code or classroom review.
    sources = store.read(job['course_id'])['sources']
    return bool(job['source_ids']) and all(
        sources.get(sid, {}).get('kind') in ('material', 'course_focus') for sid in job['source_ids'])
