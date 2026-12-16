"""Local CLI adapters. No editable commands, credentials or global configuration."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory, TemporaryFile

from .storage import DataError

LABELS = {'codex': 'Codex', 'claude': 'Claude Code', 'dsh': 'DeepSeek Harness'}
MODELS = {
    'claude': {'sonnet': ['low', 'medium', 'high'], 'opus': ['low', 'medium', 'high']},
    'dsh': {'deepseek-flash': ['low', 'high', 'max'], 'deepseek-v4-pro': ['low', 'high', 'max']},
}


def locate(framework):
    """Use a native CLI or the official npm entry point without invoking a shell."""
    if framework not in MODELS:
        raise DataError('未知的 Agent 框架。')
    path = shutil.which(framework + ('.exe' if os.name == 'nt' else ''))
    if path:
        return [path]
    if os.name == 'nt':
        shim = shutil.which(framework + '.cmd')
        node = shutil.which('node.exe')
        if shim and node:
            entry = {'dsh': '@deepseek-ai/dsh/lib/bin.js', 'claude': '@anthropic-ai/claude-code/cli.js'}
            script = Path(shim).parent / 'node_modules' / entry[framework]
            if script.is_file():
                return [node, str(script)]
    return []


def _command(prefix, selection, folder, slides):
    framework = selection['framework']
    model, level = selection['model'], selection['effort']
    if level not in MODELS.get(framework, {}).get(model, ()):
        raise DataError('当前框架不支持所选模型或推理强度。')
    if framework == 'claude':
        return [*prefix, '-p', '--model', model, '--effort', level, '--output-format', 'text',
                '--no-session-persistence', '--strict-mcp-config', '--tools', '' if slides else 'Read,Bash']
    # dsh takes the default model through a per-launch Cordis overlay, not --model.
    overlay = folder / 'model.patch.yml'
    overlay.write_text(json.dumps([{'id': 'agent-default-model', 'config': {
        'provider': 'deepseek-official', 'model': model, 'reasoningEffort': level}}]), encoding='utf-8')
    return [*prefix, '--profile', 'headless', '--patch', str(overlay),
            '--permission-mode', 'read-only' if slides else 'workspace-write', '-']


@contextmanager
def invocation(prefix, selection, cwd, prompt, log, *, result=None, schema=None):
    """Keep slide prompts on stdin. Do not persist CLI reasoning, credentials or tool output."""
    label = LABELS[selection['framework']]
    with TemporaryDirectory(prefix='good-student-agent-') as temp, TemporaryFile() as diagnostic:
        command = _command(prefix, selection, Path(temp), result is not None)
        log.write((json.dumps({'type': 'agent.started', 'framework': selection['framework']}) + '\n').encode())
        if result:
            prompt = ('Return only a JSON object matching this schema. No tools or Markdown fences.\n'
                      + schema.read_text(encoding='utf-8-sig') + '\n' + prompt)
        with (result.open('wb') if result else TemporaryFile()) as output:
            yield command, prompt, {'cwd': str(cwd), 'stdout': output, 'stderr': diagnostic}
        if diagnostic.tell():
            # Only log a known error category. Diagnostics may contain private course data.
            diagnostic.seek(max(0, diagnostic.tell() - 4096))
            tail = diagnostic.read().lower()
            for pattern, reason in ((b'missing_credential', '未配置凭据'), (b'not logged in', '尚未登录'),
                                    (b'invalid_credential', '认证失败'), (b'permission denied', '权限不足'),
                                    (b'unsupported_reasoning', '模型不支持该推理强度'), (b'rate limit', '触发请求限制')):
                if pattern in tail:
                    event = {'type': 'error', 'message': label + ' · ' + reason}
                    log.write((json.dumps(event) + '\n').encode('utf-8'))
                    break


def slide_result(path):
    text = path.read_text(encoding='utf-8-sig').strip()
    if text.startswith(('```json\n', '```\n')) and text.endswith('\n```'):
        text = text.split('\n', 1)[1].rsplit('\n', 1)[0]
    result = json.loads(text)
    if not isinstance(result, dict):
        raise DataError('课件讲解结果格式错误。')
    return result
