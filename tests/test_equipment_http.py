import json
import sys
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from uvyazka.core import Workspace
from uvyazka.dashboard import make_handler


def test_equipment_bridge_only_exposes_named_catalog_reads(tmp_path, monkeypatch):
    monkeypatch.setenv('UVYAZKA_CATALOG_COMMAND', sys.executable)
    calls = []

    async def catalog(command, arguments, name, values):
        calls.append((name, values))
        return {'products': [], 'sources': []}

    monkeypatch.setattr('uvyazka.equipment_http.call_catalog', catalog)
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(Workspace(tmp_path / 'state')))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}/api/equipment/'

    def post(action, body, token):
        return urlopen(Request(base+action, json.dumps(body).encode(),
                               {'Content-Type':'application/json','X-Uvyazka-Token':token}))

    try:
        with urlopen(base+'config') as response:
            config = json.load(response)
        assert config['configured']
        with pytest.raises(HTTPError) as error:
            post('product', {'query':'DEMO-12'}, '')
        assert error.value.code==403
        token = config['write_token']
        with post('product', {'query':'DEMO-12','vendor':'bolid'}, token) as response:
            assert json.load(response)=={'products':[],'sources':[]}
        with pytest.raises(HTTPError) as error:
            post('watch_catalog', {'query':'DEMO-12'}, token)
        assert error.value.code==404
        assert calls==[('get_product',{'sku':'DEMO-12','vendor':'bolid'})]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
