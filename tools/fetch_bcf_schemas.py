"""Cache the official buildingSMART schemas at reviewed SHA-256 for XML QA."""
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
import time
import hashlib
import json

ROOT=Path(__file__).resolve().parents[1]

def fetch_schema(row):
    """Retry transient network errors, never a schema integrity failure."""
    for attempt in range(4):
        try:
            with urlopen(row["url"], timeout=30) as response:
                data = response.read()
        except (URLError, TimeoutError, ConnectionError) as error:
            if isinstance(error, HTTPError):
                error.close()
                if error.code not in (408, 429, 500, 502, 503, 504):
                    raise
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
            continue
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError("BCF schema checksum mismatch: " + row["name"])
        return data


if __name__=='__main__':
    rows=json.loads((ROOT/'tools/bcf-schemas.lock.json').read_text())
    for row in rows:
        target=ROOT/'.uvyazka-build/bcf-schemas'/row['version']/row['name']
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest()==row['sha256']:continue
        data = fetch_schema(row)
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    print('Official BCF XML schemas verified:',len(rows))
