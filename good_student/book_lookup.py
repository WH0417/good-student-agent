"""Look up a book by ISBN in public catalogs and label the available access."""

from concurrent.futures import ThreadPoolExecutor
import json
import re
import unicodedata
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from .storage import DataError


def normalize_isbn(value):
    if not isinstance(value, str) or len(value) > 64:
        raise DataError('请输入有效的 ISBN-10 或 ISBN-13')
    value = unicodedata.normalize('NFKC', value).strip().upper()
    value = re.sub(r'^ISBN(?:-1[03])?\s*[:：]?\s*', '', value)
    value = re.sub(r'[\s\-‐–—]', '', value)
    if re.fullmatch(r'[0-9]{9}[0-9X]', value):
        total = sum((10-i) * (10 if c == 'X' else int(c)) for i, c in enumerate(value))
        if total % 11 == 0:
            return value
    if re.fullmatch(r'97[89][0-9]{10}', value):
        if sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(value)) % 10 == 0:
            return value
    raise DataError('ISBN 长度或校验位不正确，请核对书号')


def _equivalent(isbn):
    if len(isbn) == 13:
        return isbn
    body = '978' + isbn[:9]
    checksum = -sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(body)) % 10
    return body + str(checksum)


def _json_from(url):
    request = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'GoodStudent ISBN Lookup/0.7'})
    with urlopen(request, timeout=7) as response:
        return json.loads(response.read(2_000_000))


def _link(raw, hosts):
    try:
        address = urlsplit(raw or '')
        if (address.scheme in ('https', 'http') and address.hostname in hosts
                and not address.username and not address.password and address.port in (None, 80, 443)):
            return urlunsplit(('https', address.hostname, address.path, address.query, ''))
    except (ValueError, TypeError):
        pass
    return None


def _google(isbn):
    data = _json_from('https://www.googleapis.com/books/v1/volumes?' + urlencode({'q': f'isbn:{isbn}', 'maxResults': 5}))
    results = []
    for item in data.get('items', []):
        volume = item.get('volumeInfo') or {}
        identifiers = volume.get('industryIdentifiers') or []
        exact = False
        for row in identifiers:
            try:
                exact |= _equivalent(normalize_isbn(row.get('identifier'))) == _equivalent(isbn)
            except DataError:
                continue
        if not exact or not volume.get('title'):
            continue
        access = item.get('accessInfo') or {}
        view = access.get('viewability')
        ebook = item.get('saleInfo') or {}
        hosts = {'books.google.com', 'books.google.co.uk', 'play.google.com'}
        if view in ('ALL_PAGES', 'PARTIAL'):
            url = _link(access.get('webReaderLink'), hosts) or _link(volume.get('previewLink'), hosts)
            label = '可在线阅读' if view == 'ALL_PAGES' else '可试读'
        elif ebook.get('isEbook') and ebook.get('saleability') == 'FOR_SALE':
            url = _link(ebook.get('buyLink'), hosts)
            label = '电子书购买页'
        else:
            url, label = None, '书目'
        if not url:
            url = _link(volume.get('infoLink'), hosts)
            label = '书目'
        if url:
            results.append({'title': volume['title'], 'authors': volume.get('authors') or [],
                            'url': url, 'access': label, 'source': 'Google Books'})
    return results


def _open_library(isbn):
    data = _json_from(f'https://openlibrary.org/api/volumes/brief/isbn/{isbn}.json')
    records = data.get('records') or {}
    items = data.get('items') or []
    results = []
    hosts = {'openlibrary.org', 'archive.org', 'www.archive.org'}
    labels = {'full access': '可在线阅读', 'lendable': '可借阅', 'checked out': '已借出', 'restricted': '访问受限'}
    for key, record in records.items():
        book = record.get('data') or {}
        title = book.get('title')
        if not title:
            continue
        readers = [item for item in items if item.get('fromRecord') == key and item.get('match') == 'exact']
        url = None
        for reader in readers:
            url = _link(reader.get('itemURL'), hosts)
            if url:
                label = labels.get(reader.get('status'), '访问状态待确认')
                break
        if not url:
            url, label = _link(record.get('recordURL'), hosts), '书目'
        if url:
            results.append({'title': title, 'authors': [a.get('name', '') for a in book.get('authors', [])],
                            'url': url, 'access': label, 'source': 'Open Library'})
    return results


def lookup_isbn(value):
    isbn = normalize_isbn(value)
    providers = (_open_library, _google)
    results = []
    unavailable = 0
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        pending = [pool.submit(provider, isbn) for provider in providers]
        for task in pending:
            try:
                results.extend(task.result())
            except (OSError, ValueError, TypeError, AttributeError):
                unavailable += 1
    if not results:
        results = [
            {'title': f'ISBN {isbn}', 'authors': [], 'url': 'https://openlibrary.org/isbn/' + isbn,
             'access': '在目录中检索', 'source': 'Open Library'},
            {'title': f'ISBN {isbn}', 'authors': [], 'url': 'https://books.google.com/books?' + urlencode({'vid': f'ISBN{isbn}'}),
             'access': '在目录中检索', 'source': 'Google Books'},
        ]
    return {'isbn': isbn, 'results': results[:8], 'providers_unavailable': unavailable}
