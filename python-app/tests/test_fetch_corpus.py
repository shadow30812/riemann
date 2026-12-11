"""Exercise retries and hash verification against a loopback HTTP server."""

import hashlib
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib import import_module
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError, URLError

import pytest

BENCHMARKS = Path(__file__).resolve().parents[2] / "benchmarks"
NAME = "fixture.pdf"
PDF = b"%PDF-1.7\n%%EOF\n"
DIGEST = hashlib.sha256(PDF).hexdigest()


@pytest.fixture
def downloader(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(BENCHMARKS))
    module = import_module("fetch_corpus")
    delays = []
    monkeypatch.setattr(module, "CORPUS_DIR", str(tmp_path))
    monkeypatch.setattr(module, "sleep", delays.append)
    return module, delays


@pytest.fixture
def pdf_server(downloader, monkeypatch):
    module, _ = downloader
    replies = deque()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            status, body, length = replies.popleft()
            self.send_response(status)
            self.send_header("Content-Length", str(length))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/{NAME}"
        monkeypatch.setenv("no_proxy", "127.0.0.1")
        monkeypatch.setattr(module, "CORPUS", {NAME: (url, DIGEST, "test PDF")})
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield replies, requests
        finally:
            server.shutdown()
            thread.join()


def fetch_exit_code(module):
    with pytest.raises(SystemExit) as result:
        module.main()
    return result.value.code


def test_retries_wrapped_connection_timeout(downloader, pdf_server, tmp_path, monkeypatch):
    module, delays = downloader
    replies, requests = pdf_server
    replies.append((200, PDF, len(PDF)))
    open_url = urllib.request.urlopen
    attempts = []

    def timeout_once(*args, **kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            raise URLError(TimeoutError("timed out"))
        assert not list(tmp_path.iterdir())
        return open_url(*args, **kwargs)

    monkeypatch.setattr(urllib.request, "urlopen", timeout_once)
    assert fetch_exit_code(module) == 0
    assert len(attempts) == 2
    assert requests == [f"/{NAME}"]
    assert delays == [1]
    assert (tmp_path / NAME).read_bytes() == PDF


@pytest.mark.parametrize("first_reply", [(429, b"", 0), (503, b"", 0), (200, PDF[:5], len(PDF))])
def test_retries_temporary_http_failures_and_interrupted_responses(downloader, pdf_server, tmp_path, first_reply):
    module, delays = downloader
    replies, requests = pdf_server
    replies.extend([first_reply, (200, PDF, len(PDF))])

    assert fetch_exit_code(module) == 0
    assert requests == [f"/{NAME}"] * 2
    assert delays == [1]
    assert list(tmp_path.iterdir()) == [tmp_path / NAME]
    assert (tmp_path / NAME).read_bytes() == PDF


@pytest.mark.parametrize("status, count, backoff", [(404, 1, []), (503, 4, [1, 2, 4])])
def test_permanent_or_exhausted_failures_leave_no_file(downloader, pdf_server, tmp_path, status, count, backoff):
    module, delays = downloader
    replies, requests = pdf_server
    replies.extend([(status, b"", 0)] * count)

    with pytest.raises(HTTPError) as error:
        module.main()
    assert error.value.code == status
    assert requests == [f"/{NAME}"] * count
    assert delays == backoff
    assert not list(tmp_path.iterdir())


def test_download_with_wrong_sha256_is_rejected_without_installing_it(downloader, pdf_server, tmp_path, capsys):
    module, delays = downloader
    replies, requests = pdf_server
    bad_pdf = PDF + b"wrong bytes"
    replies.append((200, bad_pdf, len(bad_pdf)))

    assert fetch_exit_code(module) == 1
    assert requests == [f"/{NAME}"]
    assert not delays
    assert not list(tmp_path.iterdir())
    assert f"HASH MISMATCH {NAME}" in capsys.readouterr().out


@pytest.mark.parametrize("data, code", [(PDF, 0), (b"corrupt cached file", 1)])
def test_existing_pdfs_are_verified_without_redownloading(downloader, pdf_server, tmp_path, data, code):
    module, delays = downloader
    _, requests = pdf_server
    path = tmp_path / NAME
    path.write_bytes(data)

    assert fetch_exit_code(module) == code
    assert not requests
    assert not delays
    assert path.read_bytes() == data
