"""Bounded local originals for the existing browser readers.

No path input, parsing, source mutation or permanent copy. Bytes are verified
before headers are sent; large files stay on a temporary spool, not in RAM.
"""
import hashlib
import os
import shutil
import tempfile
from urllib.parse import quote
from .core import file_revision
from .model_data import ModelData

MAX_CAD_SOURCE = 64 * 1024 * 1024
MAX_BIM_SOURCE = 2 * 1024 ** 3
BIM_FORMATS = {'.ifc', '.rvt', '.nwd', '.nwc'}


def _send_bim(handler, stream, filename, size):
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/octet-stream')
    handler.send_header('Content-Length', str(size))
    handler.send_header('X-Uvyazka-Source-Name', quote(filename, safe=''))
    handler.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(filename, safe=''))
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    try:
        remaining = size
        while remaining:
            block = stream.read(min(remaining, 1024 * 1024))
            if not block:
                break
            handler.wfile.write(block)
            remaining -= len(block)
    except (BrokenPipeError, ConnectionResetError):
        pass


def serve_registered_bim(handler, workspace, query):
    record, path = workspace.source_record(query.get('project_id', ''), query.get('doc_id', ''))
    if path.suffix.casefold() not in BIM_FORMATS or record['extension'].casefold() != path.suffix.casefold():
        return handler.send({'error': '3D-вьювер открывает зарегистрированные RVT, IFC, NWD и NWC.'}, status=400)
    expected = query.get('sha256') or record['sha256']
    if expected and expected != record['sha256']:
        return handler.send({'error': 'Запрошена другая редакция модели.'}, status=409)
    if not path.is_file():
        return handler.send({'error': 'Исходник модели недоступен в подключённой папке.'}, status=404)
    with path.open('rb') as original:
        stat = os.fstat(original.fileno())
        limit = 512 * 1024 ** 2 if path.suffix.casefold() in {'.nwd', '.nwc'} else MAX_BIM_SOURCE
        if stat.st_size > limit:
            return handler.send({'error': f'Исходник превышает лимит вьювера {limit // 1024 ** 2} МиБ. Откройте отдельную модель или более лёгкую сборку.'}, status=413)
        if (stat.st_size, stat.st_mtime_ns) != (record['size_bytes'], record['mtime_ns']):
            return handler.send({'error': 'Модель изменилась после регистрации. Обновите карточку источника.'}, status=409)
        if not expected:
            return _send_bim(handler, original, path.name, stat.st_size)
        with tempfile.SpooledTemporaryFile(max_size=4 * 1024 * 1024) as copy:
            checksum = hashlib.sha256()
            remaining = stat.st_size
            while remaining and (block := original.read(min(remaining, 1024 * 1024))):
                copy.write(block)
                checksum.update(block)
                remaining -= len(block)
            if remaining or checksum.hexdigest() != expected or file_revision(os.fstat(original.fileno())) != file_revision(stat):
                return handler.send({'error': 'Исходник изменился во время чтения.'}, status=409)
            copy.seek(0)
            return _send_bim(handler, copy, path.name, stat.st_size)


def serve_original(handler, workspace, query):
    project, dataset, object_id, sha = (query.get(k, '') for k in ('project_id', 'dataset_id', 'object_id', 'sha256'))
    if len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha):
        raise ValueError('Pinned SHA-256 required')
    service = ModelData(workspace)
    # Object lookup prevents accepting a locator from a different saved dataset.
    part = service.object(project, dataset, object_id, max_chars=100, verify_source=True)
    source = part['source']
    if source.get('format') not in {'dwg', 'dxf'}:
        return handler.send({'error': 'Only registered CAD originals are served here'}, status=400)
    if source.get('sha256') != sha or part['freshness']['status'] != 'content_hash_matches':
        return handler.send({'error': 'Source revision changed'}, status=409)
    record, path = workspace.source_record(project, source['doc_id'])
    if path.stat().st_size > MAX_CAD_SOURCE:
        return handler.send({'error': 'CAD original exceeds the 64 MiB viewer budget; saved properties remain available'}, status=413)
    with tempfile.SpooledTemporaryFile(max_size=4 * 1024 * 1024) as copy:
        checksum = hashlib.sha256()
        size = 0
        with path.open('rb') as original:
            while block := original.read(64 * 1024):
                size += len(block)
                if size > MAX_CAD_SOURCE:
                    return handler.send({'error': 'CAD original exceeds viewer budget'}, status=413)
                checksum.update(block)
                copy.write(block)
        # This checks the exact delivered copy, including changes after preflight.
        if checksum.hexdigest() != sha:
            return handler.send({'error': 'Source changed while reading'}, status=409)
        copy.seek(0)
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/octet-stream')
        handler.send_header('Content-Length', str(size))
        handler.send_header('X-Uvyazka-Source-SHA256', sha)
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        shutil.copyfileobj(copy, handler.wfile, 64 * 1024)
