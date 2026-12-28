"""Offline checks for fetching pinned BCF schemas during XML validation."""
from hashlib import sha256
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from tools import fetch_bcf_schemas as schemas


ROW = {"name": "sample.xsd", "url": "https://example.invalid/sample.xsd",
       "sha256": sha256(b"schema").hexdigest()}


@pytest.mark.parametrize("status,expected", [(503, 4), (404, 1)])
def test_download_failure_is_bounded(monkeypatch, status, expected):
    read = Mock(side_effect=HTTPError(ROW["url"], status, "Unavailable", {}, None))
    pause = Mock()
    monkeypatch.setattr(schemas, "urlopen", read)
    monkeypatch.setattr(schemas.time, "sleep", pause)
    with pytest.raises(HTTPError):
        schemas.fetch_schema(ROW)
    assert read.call_count == expected
    assert pause.call_count == expected - 1


@pytest.mark.parametrize("data", [b"schema", b"unexpected"])
def test_verify_after_retry(monkeypatch, data):
    read = Mock(side_effect=[HTTPError(ROW["url"], 503, "Busy", {}, None), BytesIO(data)])
    monkeypatch.setattr(schemas, "urlopen", read)
    monkeypatch.setattr(schemas.time, "sleep", Mock())
    if data == b"schema":
        assert schemas.fetch_schema(ROW) == data
    else:
        with pytest.raises(ValueError, match="checksum mismatch"):
            schemas.fetch_schema(ROW)
    assert read.call_count == 2
