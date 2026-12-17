"""Printable offline copy of one saved paper and its separate answer key."""
from html import escape
from base64 import b64encode

from .packages import answer_basis_label
from .storage import DataError


def printable_paper(result, locale, *, original_page=None):
    en = locale == 'en'

    def label(zh, english):
        return english if en else zh

    def safe(value):
        return escape(str(value if value is not None else ''))

    def references(items):
        lines = []
        for ref in items or []:
            locator = ref.get('locator') or {}
            parts = [str(ref.get('filename') or ref.get('file') or ref.get('source_id') or '')]
            for key, prefix in [('page', label('页', 'p.')), ('slide', label('幻灯片', 'slide')),
                                ('text_block', label('文本块', 'block')), ('paragraph', label('段', 'paragraph')),
                                ('time_start', label('起始时间', 'start'))]:
                if key in locator:
                    parts.append(f'{prefix} {locator[key]}')
            if ref.get('question_label'):
                parts.append(str(ref['question_label']))
            lines.append(safe(' · '.join(parts)))
        return '<small>' + '<br>'.join(lines) + '</small>' if lines else ''

    sheet = result['paper']
    title = safe(sheet['title'])
    bank = {item['id']: item for item in result['questions']}
    questions = [f'<h1>{title}</h1>', references(sheet.get('source_refs'))]
    if sheet.get('total_points') is not None:
        questions.append(f'<p>{label("总分", "Total points")} {safe(sheet["total_points"])}</p>')
    answers = [f'<h1>{label("参考答案与解析", "Answers and explanations")}</h1>']
    number = 0
    figures = {}
    for section in sheet['sections']:
        heading = safe(section['title'])
        if section.get('points') is not None:
            heading += f' · {safe(section["points"])} {label("分", "points")}'
        questions.append(f'<h2>{heading}</h2>')
        answers.append(f'<h2>{heading}</h2>')
        for qid in section['question_ids']:
            number += 1
            item = bank[qid]
            options = ''.join(f'<p>{safe(option)}</p>' for option in item.get('options', []))
            source = references(item.get('question_source', {}).get('refs'))
            if original_page and item.get('requires_original_page'):
                for ref in item.get('question_source', {}).get('refs', []):
                    page = ref['locator'].get('page')
                    if not page or not ref.get('filename', '').lower().endswith('.pdf'):
                        continue
                    key = ref['source_id'], page
                    if key not in figures:
                        caption = label(f'第 {page} 页原图', f'Original page {page}')
                        try:
                            png = original_page(*key)
                            img = f'<img alt="{caption}" src="data:image/png;base64,{b64encode(png).decode()}">'
                        except (DataError, OSError):
                            img = label('此页未能嵌入，请参考原文件。', 'See the original file for this page.')
                        figures[key] = f'<figure id="source-{page}"><figcaption>{caption}</figcaption>{img}</figure>'
                    source += f'<a href="#source-{page}">' + label(
                        f'查看第 {page} 页图表（可能含答案）', f'View page {page} (may include answers)') + '</a> '
            questions.append(f'<article><p><b>{number}.</b> {safe(item["question"])}</p>{options}{source}</article>')
            evidence = references(item.get('answer_source_refs'))
            explanation_refs = references(item.get('explanation_source_refs'))
            if explanation_refs:
                evidence += f'<p>{label("解析出处", "Explanation sources")}</p>{explanation_refs}'
            answers.append(f'<article><p><b>{number}. {answer_basis_label(item, english=en)}</b></p>'
                           f'<p>{safe(item["answer"])}</p><p>{safe(item["explanation"])}</p>{evidence}</article>')
    style = ('body{font:1rem/1.6 system-ui,sans-serif;max-width:54rem;margin:2rem auto;padding:0 1rem}'
             'p,small{white-space:pre-wrap;overflow-wrap:anywhere}article{margin-bottom:1.6rem}'
             'small{color:#44535b}.answers{margin-top:4rem}img{max-width:100%}figure{margin:2rem 0}'
             '@media print{.answers,figure{break-before:page}h2{break-after:avoid}}')
    return (f'<!doctype html><html lang="{label("zh-CN", "en")}"><meta charset="utf-8"><title>{title}</title>'
            f'<style>{style}</style><main>{"".join(questions)}<section class="answers">{"".join(answers)}</section>'
            f'{"".join(figures.values())}</main></html>')
