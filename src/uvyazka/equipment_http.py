"""Read-only dashboard access to the configured Equipment Catalog MCP."""

import asyncio
import json
import os
from pathlib import Path
import re

ROOT = '/api/equipment/'
ACTIONS = {'vendors', 'search', 'product'}


def configuration():
    command = os.environ.get('UVYAZKA_CATALOG_COMMAND', '').strip()
    if not command:
        return None
    arguments = json.loads(os.environ.get('UVYAZKA_CATALOG_ARGS', '[]'))
    if not isinstance(arguments, list) or not all(isinstance(arg, str) for arg in arguments):
        raise ValueError('UVYAZKA_CATALOG_ARGS должен содержать JSON-массив строк')
    executable = Path(command).expanduser()
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError('Укажите полный путь к исполняемому файлу каталога')
    return str(executable), arguments


def tool_arguments(action, data):
    if action == 'vendors' and not data:
        return 'list_vendors', {}
    if action not in {'search', 'product'} or data.keys() - {'query', 'vendor'}:
        raise ValueError('Некорректный запрос к каталогу')
    query = data.get('query', '')
    vendor = data.get('vendor', 'all')
    limit = 80 if action == 'product' else 120
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= limit:
        raise ValueError('Введите название или артикул')
    if not isinstance(vendor, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,60}', vendor):
        raise ValueError('Выберите производителя')
    if action == 'product':
        return 'get_product', {'sku': query.strip(), 'vendor': vendor}
    return 'search_products', {'query': query.strip(), 'vendor': vendor, 'limit': 8}


async def call_catalog(command, arguments, name, values):
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=command, args=arguments)
    with anyio.fail_after(55):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                response = await session.call_tool(name, values)
    if response.isError or not isinstance(response.structuredContent, dict):
        raise ValueError('Каталог MCP не вернул карточку или список производителей')
    return response.structuredContent


def serve_get(handler, token, path):
    if path != ROOT + 'config':
        return False
    try:
        configured = configuration() is not None
        message = '' if configured else 'Подключите локальный сервер каталога в настройках запуска Увязки.'
    except ValueError as error:
        configured, message = False, str(error)
    handler.send({'configured': configured, 'message': message, 'write_token': token})
    return True


def serve_post(handler, path):
    action = path.removeprefix(ROOT)
    if action not in ACTIONS:
        return handler.send({'error': 'Неизвестный запрос к каталогу'}, status=404)
    if (handler.headers.get('Transfer-Encoding') or
            handler.headers.get('Content-Type', '').split(';')[0] != 'application/json'):
        raise ValueError('Ожидается JSON-запрос')
    size = int(handler.headers.get('Content-Length', 0))
    if not 2 <= size <= 4096:
        raise ValueError('Некорректный размер запроса каталога')
    handler.connection.settimeout(65)
    raw = handler.rfile.read(size)
    if len(raw) != size:
        raise ValueError('Запрос каталога получен не полностью')
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('Ожидается объект JSON')
    name, values = tool_arguments(action, data)
    settings = configuration()
    if settings is None:
        return handler.send({'error': 'Каталог MCP не подключён'}, status=503)
    try:
        result = asyncio.run(call_catalog(*settings, name, values))
    except ValueError as error:
        return handler.send({'error': str(error)}, status=502)
    except Exception:
        return handler.send({'error': 'Каталог MCP недоступен или не ответил вовремя. Повторите запрос.'}, status=503)
    return handler.send(result)
