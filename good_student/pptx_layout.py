"""Bridge explicit PowerPoint tab stops to Impress on a temporary copy."""

import re
import shutil
from xml.dom import minidom
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
from zlib import error as ZlibError


_DRAWING = 'http://schemas.openxmlformats.org/drawingml/2006/main'
_PRESENTATION = 'http://schemas.openxmlformats.org/presentationml/2006/main'


def _children(node, name):
    return [child for child in node.childNodes
            if child.namespaceURI == _DRAWING and child.localName == name]


def _leading_tabs(paragraph):
    """Resolve left-aligned leading tabs only, never tabs within a text line."""
    properties = _children(paragraph, 'pPr')
    if not properties or _children(paragraph, 'br') or _children(paragraph, 'fld'):
        return False
    props = properties[0]
    stops = _children(props, 'tabLst')
    if (not stops or props.getAttribute('algn') not in ('', 'l')
            or props.getAttribute('rtl') not in ('', '0', 'false')
            or any(props.getAttribute(key) not in ('', '0') for key in ('marL', 'indent', 'lvl'))
            or any(_children(props, key) for key in ('buAutoNum', 'buChar', 'buBlip'))):
        return False
    # A run boundary may occur in the middle of a string of tabs.
    parts = [node for run in _children(paragraph, 'r') for text in _children(run, 't')
             for node in text.childNodes if node.nodeType == node.TEXT_NODE]
    value = ''.join(node.data for node in parts)
    tail = value.lstrip('\t')
    count = len(value) - len(tail)
    tabs = _children(stops[0], 'tab')[:count]
    if (not count or not tail.strip() or '\t' in tail or len(tabs) != count
            or any(tab.getAttribute('algn') not in ('', 'l') for tab in tabs)):
        return False
    positions = [int(tab.getAttribute('pos')) for tab in tabs]
    if not (0 < positions[0] and positions == sorted(set(positions)) and positions[-1] <= 51206400):
        return False
    # Both attributes are EMUs. Impress otherwise advances each tab by defTabSz.
    props.setAttribute('marL', str(positions[-1]))
    for node in parts:
        taken = min(count, len(node.data))
        node.data = node.data[taken:]
        count -= taken
        if not count:
            break
    return True


def _layout(xml):
    if b'tabLst' not in xml or b'<!DOCTYPE' in xml or b'<!ENTITY' in xml:
        return None
    # Keep namespace prefixes, including those referenced by mc:Ignorable.
    with minidom.parseString(xml) as doc:
        changed = False
        autofit = []
        for body in doc.getElementsByTagNameNS(_PRESENTATION, 'txBody'):
            props = _children(body, 'bodyPr')
            if (not props or props[0].getAttribute('wrap') != 'none'
                    or props[0].getAttribute('vert') not in ('', 'horz')):
                continue
            for paragraph in _children(body, 'p'):
                changed |= _leading_tabs(paragraph)
            autofit.extend(_children(props[0], 'spAutoFit'))
        if not changed:
            return None
        # For explicitly unwrapped text on these slides, retain the saved
        # geometry. Impress auto-fit can wrap the last word over the next box.
        for node in autofit:
            name = f'{node.prefix}:noAutofit' if node.prefix else 'noAutofit'
            doc.renameNode(node, _DRAWING, name)
        return doc.toxml(encoding='utf-8')


def for_impress(path, work):
    """Return an ephemeral view of affected decks. Never unpack member paths."""
    if path.suffix.lower() != '.pptx':
        return path
    try:
        with ZipFile(path) as deck:
            entries = deck.infolist()
            slides = [item for item in entries if re.fullmatch(r'ppt/slides/slide[0-9]+\.xml', item.filename)]
            if (sum(i.file_size for i in entries) > 512 << 20
                    or sum(i.file_size for i in slides) > 32 << 20):
                return path
            changes = {}
            for slide in slides:
                if slide.file_size <= 4 << 20:
                    adjusted = _layout(deck.read(slide))
                    if adjusted:
                        changes[slide] = adjusted
            if not changes:
                return path
            copy = work / 'impress.pptx'
            with ZipFile(copy, 'x', ZIP_DEFLATED, compresslevel=1) as output:
                for item in entries:
                    if item in changes:
                        output.writestr(item.filename, changes[item])
                    else:
                        with deck.open(item) as src, output.open(item.filename, 'w') as dst:
                            shutil.copyfileobj(src, dst, 1 << 20)
            return copy
    except (BadZipFile, ExpatError, OSError, RuntimeError, ValueError, ZlibError):
        # Compatibility is optional. Leave unsupported inputs to the renderer.
        return path
