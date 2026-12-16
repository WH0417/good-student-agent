"""Explicit consent tied to a course, selected source versions and execution framework."""
from __future__ import annotations

from copy import deepcopy
import json

from . import model_policy
from .agent_backends import LABELS
from .storage import DataError, atomic_json, file_lock, now


def _target(framework):
    return {'framework': framework, 'destination': {
        'codex': '已登录的 Codex（OpenAI）后台执行器',
        'claude': 'Claude Code（使用该框架已配置的服务）',
        'dsh': 'DeepSeek Harness（deepseek-official）'}[framework]}


class ConsentManager:

    def __init__(self, service):
        self.service = service
        self.path = service.store.root / '.workbench/consents.json'

    def _read(self):
        if not self.path.exists():
            return {}
        try:
            result = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise DataError('授权记录无法读取，未自动允许资料发送。') from exc
        if not isinstance(result, dict):
            raise DataError('授权记录格式异常，未自动允许资料发送。')
        return result

    def _grant_for(self, course_id, framework):
        grant = self._read().get(course_id, {})
        # The only destination available before framework selection was Codex.
        return grant if grant.get('framework', 'codex') == framework else {}

    def check(self, job, framework=None):
        framework = framework or model_policy.active_framework(self.service.store)
        grant = self._grant_for(job['course_id'], framework)
        allowed = set(grant.get('source_sha256', []))
        return bool(grant.get('allowed') and all(s.get('sha256') and s['sha256'] in allowed
                                               for s in job.get('input_sources', [])))

    def describe(self, course_id):
        self.service.store.course_header(course_id)
        try:
            framework = model_policy.active_framework(self.service.store)
        except DataError as exc:
            # Leave the settings screen usable, with no implicit destination or permission.
            return {'allowed': False, 'source_count': 0, 'destination': None, 'error': str(exc)}
        grant = self._grant_for(course_id, framework)
        return {'allowed': bool(grant.get('allowed')), 'source_count': len(set(grant.get('source_sha256', []))),
                **_target(framework), 'granted_at': grant.get('granted_at')}

    def annotate(self, job, *, course_name=None):
        result = deepcopy(job)
        requires_model = job['kind'] not in ('media', 'slides') and (job['kind'] != 'paper' or bool(job.get('paper_missing')))
        try:
            framework = model_policy.active_framework(self.service.store)
        except DataError as exc:
            result.update(authorization_required=False, authorization={'error': str(exc)})
            return result
        required = requires_model and job['status'] in ('queued', 'waiting_agent') and not self.check(job, framework)
        result['authorization_required'] = required
        result['authorization'] = {'required': required, 'course_id': job['course_id'],
            'course_name': course_name if course_name is not None else self.service.store.course_header(job['course_id'])['name'],
            'source_count': len(job.get('input_sources', [])),
            'source_names': [s.get('filename') or '课程资料' for s in job.get('input_sources', [])],
            **_target(framework),
            'message': '仅用于本课程复习生成、答疑与答案复核；新增资料或换课程需再次确认。'}
        return result

    def grant(self, course_id, job_id, expected_framework='codex'):
        from .jobs import JobManager
        job = JobManager(self.service).read(course_id, job_id)
        hashes = [s.get('sha256') for s in job.get('input_sources', [])]
        if any(not isinstance(value, str) or not value for value in hashes):
            raise DataError('资料版本缺失，不能授予不明确的访问范围。')
        with file_lock(self.path.with_suffix('.lock')):
            framework = model_policy.active_framework(self.service.store)
            if framework != expected_framework:
                raise DataError('执行框架已改变，请刷新后重新确认授权对象。')
            # A concurrent deletion may have removed the grant after the job was read.
            self.service.store.course_header(course_id)
            data = self._read()
            previous = data.get(course_id, {})
            if previous.get('framework', 'codex') != framework or not previous.get('allowed'):
                previous = {}
            old_hashes = previous.get('source_sha256', []) if previous.get('allowed') else []
            data[course_id] = {'allowed': True, **_target(framework),
                'source_sha256': sorted(set(old_hashes) | set(hashes)),
                'source_ids': sorted(set(previous.get('source_ids', [])) | set(job['source_ids'])),
                'granted_at': now(), 'scope_job_id': job_id,
                'user_statement': f'用户在工作台确认允许 {LABELS[framework]} 处理本课程选中资料及必要学习记录。'}
            atomic_json(self.path, data)
        return self.describe(course_id)

    def delete_course(self, course_id, name):
        """Keep background claims and grants out until the course becomes unavailable."""
        from .jobs import ACTIVE_STATUSES, JobManager

        store = self.service.store
        jobs = JobManager(self.service)
        store.course_header(course_id)
        with store.lifecycle_lock(), file_lock(store.contained(course_id, 'jobs/.intake.lock'), timeout=15), jobs._lock(course_id):
            if any(job['status'] in ACTIVE_STATUSES for job in jobs.list(course_id)):
                raise DataError('本课程有未结束的任务，请先完成或取消任务。')
            with file_lock(store.contained(course_id, '.write.lock')), file_lock(self.path.with_suffix('.lock')):
                course = store.course_header(course_id)
                if not name or course['name'] != name:
                    raise DataError('课程名称已变化，请刷新后重新确认。')
                grants = self._read()
                if course_id not in grants:
                    return store.mark_deleted(course_id, course['name'])
                previous = grants.pop(course_id)
                atomic_json(self.path, grants)
                try:
                    return store.mark_deleted(course_id, course['name'])
                except OSError:
                    # A failed marker write must not change the still-active course.
                    grants[course_id] = previous
                    atomic_json(self.path, grants)
                    raise

    def revoke(self, course_id):
        with file_lock(self.path.with_suffix('.lock')):
            self.service.store.course_header(course_id)
            data = self._read()
            grant = data.get(course_id, {})
            data[course_id] = {**grant, 'allowed': False, 'revoked_at': now()}
            atomic_json(self.path, data)
        return self.describe(course_id)
