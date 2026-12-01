"""
The test harness itself (conftest.py): tests can't reach the internet, and
deleting leftover widgets lets queued work start, then waits for the workers
it starts, before anything is deleted.
"""

import http.server
import threading
import time

import pytest
import requests
import shiboken6
from conftest import delete_widgets
from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QWidget

from riemann.ui.threads import track


def test_requests_to_other_hosts_fail_at_once():
    start = time.monotonic()
    with pytest.raises(requests.ConnectionError):
        requests.get("https://api.crossref.org/works/10.1000/x", timeout=(3.0, 5.0))
    assert time.monotonic() - start < 0.5


def test_requests_to_this_computer_still_work():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert requests.get(f"http://127.0.0.1:{server.server_port}/", timeout=5).text == "ok"
    finally:
        server.shutdown()
        server.server_close()


class _SlowWorker(QThread):
    def run(self):
        self.msleep(300)


def test_work_queued_before_deletion_runs_and_is_waited_for(qapp):
    widget = QWidget()
    started = []

    def start_lookup():
        worker = _SlowWorker(widget)
        started.append(worker)
        track(worker).start()

    QTimer.singleShot(0, widget, start_lookup)
    delete_widgets(qapp, [widget])
    assert len(started) == 1
    assert not shiboken6.isValid(widget)
