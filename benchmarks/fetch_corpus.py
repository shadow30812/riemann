"""Download the benchmark PDFs into benchmarks/corpus.

Retry transient network failures with bounded backoff. Publish a download
atomically after its SHA-256 matches the pin. Check existing files against
the same pins.
"""

import hashlib
import os
import sys
import tempfile
import urllib.request
from errno import EHOSTUNREACH, ENETUNREACH, ETIMEDOUT
from http.client import IncompleteRead
from socket import EAI_AGAIN, gaierror
from time import sleep
from urllib.error import HTTPError, URLError

from _common import CORPUS, CORPUS_DIR

RETRY_DELAYS = (1, 2, 4)
RETRY_HTTP_STATUS = {408, 429, 500, 502, 503, 504}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def transient(error):
    if isinstance(error, HTTPError):
        return error.code in RETRY_HTTP_STATUS
    if isinstance(error, URLError):
        error = error.reason
    if isinstance(error, gaierror):
        return error.errno == EAI_AGAIN
    return isinstance(error, (TimeoutError, ConnectionError, IncompleteRead)) or (
        isinstance(error, OSError) and error.errno in {EHOSTUNREACH, ENETUNREACH, ETIMEDOUT}
    )


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read()
        except (OSError, IncompleteRead) as error:
            if isinstance(error, HTTPError):
                error.close()
            if attempt == len(RETRY_DELAYS) or not transient(error):
                raise
            delay = RETRY_DELAYS[attempt]
            print(f"Retrying {url} in {delay}s after {error}", file=sys.stderr, flush=True)
            sleep(delay)


def publish(path, data):
    with tempfile.TemporaryDirectory(dir=os.path.dirname(path), prefix=".corpus-") as folder:
        partial = os.path.join(folder, os.path.basename(path))
        with open(partial, "wb") as output:
            output.write(data)
        os.replace(partial, path)


def main():
    os.makedirs(CORPUS_DIR, exist_ok=True)
    ok = True
    for name, (url, digest, _desc) in CORPUS.items():
        path = os.path.join(CORPUS_DIR, name)
        if os.path.exists(path):
            actual = sha256(path)
        else:
            print(f"downloading {name} from {url}", flush=True)
            data = download(url)
            actual = hashlib.sha256(data).hexdigest()
            if actual == digest:
                publish(path, data)
        if actual != digest:
            ok = False
            print(f"HASH MISMATCH {name}: expected {digest}, got {actual}")
        else:
            print(f"ok {name}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
