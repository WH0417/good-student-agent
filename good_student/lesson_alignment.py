"""Join reviewed teaching to the current package, never to a shared deck cache."""
from collections import OrderedDict
from copy import deepcopy
from hashlib import sha256
import json
from threading import Lock

from .classroom_match import realign_teaching


def slide_evidence(item, sources):
    """A review may see only the proposed pages of selected teaching materials."""
    result = []
    for ref in item.get('page_refs', []):
        sid, number = ref.get('source_id'), ref.get('page')
        source = sources.get(sid, {})
        if source.get('kind') != 'material' or type(number) is not int:
            continue
        text = next((p.get('text') for p in source.get('pages', []) if p['number'] == number), '')
        if text and text.strip():
            result.append({'source_id': sid, 'page': number, 'excerpt': text.strip()[:320]})
        if len(result) == 2:
            break
    return result


# Course snapshots are read on navigation, polling and export. Keep only derived
# identifiers, never the transcript, question or explanation in this cache.
_links = OrderedDict()
_lock = Lock()
_fields = ('chapter_ids', 'page_refs', 'question_ids', 'comparison_ids', 'alignment')


def project_teaching(bundle, state):
    items = bundle['classroom']['items']
    if not any(i.get('kind') in ('knowledge', 'example', 'tip', 'pitfall', 'extension') for i in items):
        return
    manifest = bundle['manifest']
    versions = {v['id']: v.get('sha256') for v in manifest.get('input_sources', [])}
    sources = {sid: state['sources'][sid] for sid in manifest['source_ids'] if sid in state['sources']
               and (not versions.get(sid) or state['sources'][sid].get('sha256') == versions[sid])}
    chapters = {c['id']: c for c in bundle['chapters']}
    plans = [{**p, **chapters.get(p['id'], {})} for p in manifest['chapters']]
    comparisons = bundle.get('comparisons', [])
    # Include corrected OCR text, edited scopes/decisions and the current practice
    # bank. A package id alone is insufficient for previews and revised chapters.
    material = [(sid, s.get('filename'), s.get('kind'), s.get('location_type'), s.get('pages'))
                for sid, s in sources.items() if s.get('kind') == 'material']
    digest = sha256(json.dumps([manifest['id'], material, items, plans, comparisons],
                               ensure_ascii=False).encode()).digest()
    with _lock:
        hit = _links.get(digest)
        if hit is not None:
            _links.move_to_end(digest)
    if hit is not None:
        for item in items:
            if item['id'] in hit:
                item.update(deepcopy(hit[item['id']]))
        return
    realign_teaching(items, sources, plans, comparisons)
    links = {i['id']: {k: i[k] for k in _fields if k in i} for i in items if i.get('alignment')}
    with _lock:
        _links[digest] = deepcopy(links)
        while len(_links) > 6:
            _links.popitem(last=False)
