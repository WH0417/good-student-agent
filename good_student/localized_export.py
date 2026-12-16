"""Build a reading-language archive alongside the original study records."""
import json
import re
import zipfile


def _document_parts(text, diagram, filenames):
    literals = [r"`[^`\n]+`", r"<a\s+id=[^>]+></a>", r"\]\([^()\n]+\)",
                r"\[", r"\*\*", r"__", r"\|", r"▶\ufe0f?", r"^\s*(?:#{1,6}\s+|[-*>]\s+|\d+[.)]\s+)"]
    literals.extend(re.escape(name) for name in sorted(filter(None, filenames), key=len, reverse=True))
    markup = re.compile("(" + "|".join(literals) + ")")
    fenced = None
    mindmap = False
    for line in text.splitlines(keepends=True):
        bare = line.rstrip('\r\n')
        trimmed = bare.strip()
        fence = re.match(r"`{3,}|~{3,}", trimmed)
        if fence:
            if fenced is None:
                fenced = fence[0]
                diagram = trimmed[len(fenced):].strip().lower() == 'mermaid'
                mindmap = False
            elif trimmed.startswith(fenced) and trimmed == fence[0]:
                fenced = None
                diagram = False
            yield False, line
            continue
        if diagram:
            if trimmed == 'mindmap' or trimmed.startswith(('flowchart ', 'graph ')):
                mindmap = trimmed == 'mindmap'
                yield False, line
            elif trimmed.startswith('%%') or not trimmed:
                yield False, line
            else:
                # Only replace node labels. Keep IDs, edge syntax and indentation.
                matches = list(re.finditer(r'\(\(([^()\n]+)\)\)|\["([^"\n]+)"\]|\[([^\[\]\n]+)\]', bare))
                end = 0
                for match in matches:
                    start_label, end_label = match.span(match.lastindex)
                    yield False, bare[end:start_label]
                    yield True, bare[start_label:end_label]
                    end = end_label
                yield mindmap and not matches, bare[end:]
                yield False, line[len(bare):]
            continue
        if fenced or not trimmed:
            yield False, line
            continue
        for i, part in enumerate(markup.split(bare)):
            if part:
                yield i % 2 == 0 and bool(part.strip()), part
        yield False, line[len(bare):]


def write_study_archive(directory, locale, translate, filenames):
    files = sorted(path for path in directory.rglob('*') if path.is_file())
    archive = directory / '复习资料.zip'
    temporary = archive.with_suffix('.zip.tmp')
    try:
        with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as zipped:
            for path in files:
                relative = path.relative_to(directory).as_posix()
                if path in (archive, temporary):
                    continue
                if not locale or path.suffix not in ('.md', '.mmd'):
                    if not locale or relative != 'export_manifest.json':
                        zipped.write(path, relative)
                    continue
                parts = list(_document_parts(path.read_text(encoding='utf-8'), path.suffix == '.mmd', filenames))
                keys = list(dict.fromkeys(text for prose, text in parts if prose))
                translated = {}
                for i in range(0, len(keys), 32):
                    batch = keys[i:i + 32]
                    translated.update(zip(batch, translate(batch, locale), strict=True))
                zipped.writestr(relative, ''.join(translated[text] if prose else text for prose, text in parts))
                zipped.write(path, 'original/' + relative)
            if locale:
                manifest = json.loads((directory / 'export_manifest.json').read_text(encoding='utf-8'))
                manifest.update(study_locale=locale, original_directory='original/',
                                files=sorted([*zipped.namelist(), 'export_manifest.json']))
                zipped.writestr('export_manifest.json', json.dumps(manifest, indent=2, ensure_ascii=False))
        temporary.replace(archive)
        return archive
    finally:
        temporary.unlink(missing_ok=True)
