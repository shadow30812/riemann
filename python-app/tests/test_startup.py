"""Exercise the supervisor and the source and packaged app entry points.

Set RIEMANN_TEST_PACKAGED_LAUNCHER to the Linux build's Riemann launcher to
include the packaged smoke test. The source smoke test uses an absent Qt
platform plugin so it also runs on CI hosts without the XCB dependencies.
"""

import json
import os
import runpy
import subprocess
import sys
from importlib import util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace

import pytest

from riemann import startup

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux startup supervisor")
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def launch_env(tmp_path, monkeypatch):
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.delenv(startup.TOKEN_ENV, raising=False)
    monkeypatch.delenv("LD_LIBRARY_PATH", raising=False)
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "python-app"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_QUICK_BACKEND", "software")
    monkeypatch.setenv("QTWEBENGINE_DISABLE_SANDBOX", "1")
    monkeypatch.setenv("RIEMANN_SMOKE_TEST", "1000")
    for key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        directory = tmp_path / key
        directory.mkdir()
        monkeypatch.setenv(key, str(directory))
    with TemporaryDirectory(prefix="riemann-launch-") as temp:
        monkeypatch.setenv("TMPDIR", temp)
        yield tmp_path / "XDG_CACHE_HOME" / "Riemann"


def test_matching_fingerprint_skips_validation_until_inputs_change(launch_env, tmp_path, monkeypatch, capfd):
    child = tmp_path / "child.py"
    launch = (
        "import sys; from riemann import startup; startup.begin_child();"
        "print(startup._validate); startup.milestone('ready', sys.argv[1])"
    )
    child.write_text(launch)
    library = tmp_path / "libQt.so"
    library.write_bytes(b"old")
    command = [sys.executable, str(child), json.dumps([str(library)])]
    machine = ("first device", "first OS", "kernel", "build", "architecture")
    monkeypatch.setattr(startup, "_machine", lambda: machine)

    def start(requirements, expected_validation=True):
        assert startup.supervise(command, [], requirements, "test") == 0
        assert capfd.readouterr().out.strip() == str(expected_validation)

    record = launch_env / "startup-test.json"
    start("requirements 1")
    first = record.read_bytes()
    modified = record.stat().st_mtime_ns
    start("requirements 1", expected_validation=False)
    assert record.read_bytes() == first
    assert record.stat().st_mtime_ns == modified
    start("requirements 2")
    second = record.read_bytes()
    assert second != first
    machine = ("first device", "upgraded OS", "kernel", "build", "architecture")
    start("requirements 2")
    third = record.read_bytes()
    assert third != second
    library.write_bytes(b"new")
    start("requirements 2")
    fourth = record.read_bytes()
    assert fourth != third
    machine = ("new device", "upgraded OS", "kernel", "build", "architecture")
    start("requirements 2")
    assert record.read_bytes() != fourth


def test_handoff_never_validates_or_reports_failure(launch_env):
    command = [
        sys.executable, "-c",
        "from riemann import startup; startup.begin_child(); startup.milestone('handoff')",
    ]
    assert startup.supervise(command, [], "requirements", "test") == 0
    assert not launch_env.exists()


def test_non_linux_launch_skips_the_supervisor(monkeypatch):
    from riemann import __main__ as entry

    app = ModuleType("riemann.app")
    started = []
    app.run = lambda: started.append(True)
    monkeypatch.setitem(sys.modules, "riemann.app", app)
    monkeypatch.setattr(sys, "platform", "win32")

    def unexpected_supervision(*args, **kwargs):
        pytest.fail("Non-Linux startup called the Linux supervisor")

    monkeypatch.setattr(startup, "supervise", unexpected_supervision)
    entry.main()
    assert started == [True]


def test_failed_revalidation_preserves_the_record_and_retries(launch_env, tmp_path):
    child = tmp_path / "check.py"
    child.write_text(
        "import sys\n"
        "from riemann import startup\n"
        "startup.begin_child()\n"
        "if '--missing-pdfium' in sys.argv:\n"
        "    startup.milestone('requirements')\n"
        "    startup.milestone('requirements-failed')\n"
        "    print('PDF engine validation failed: Could not load PDFium', file=sys.stderr)\n"
        "startup.window_ready()\n",
        encoding="utf-8",
    )
    command = [sys.executable, str(child)]
    record = launch_env / "startup-test.json"
    assert startup.supervise(command, [], "before upgrade", "test") == 0
    previous_fingerprint = record.read_bytes()
    previous_mtime = record.stat().st_mtime_ns

    assert startup.supervise(command, ["--missing-pdfium"], "after upgrade", "test") == 0
    report = (launch_env / "startup-report.txt").read_text(encoding="utf-8")
    assert "opened with a core dependency failure" in report
    assert "Could not load PDFium" in report
    assert record.read_bytes() == previous_fingerprint
    assert record.stat().st_mtime_ns == previous_mtime
    assert startup.Validation(record, "after upgrade", force=False).needed

    assert startup.supervise(command, [], "after upgrade", "test") == 0
    assert record.read_bytes() != previous_fingerprint
    assert not startup.Validation(record, "after upgrade", force=False).needed


def test_explicit_diagnosis_checks_dependencies_without_rewriting_a_valid_record(launch_env, capfd):
    command = [
        sys.executable, "-c",
        "import os; from riemann import startup; startup.begin_child();"
        "print(startup._validate, os.environ.get('QT_DEBUG_PLUGINS')); startup.window_ready()",
    ]
    assert startup.supervise(command, [], "requirements", "test") == 0
    capfd.readouterr()
    record = launch_env / "startup-test.json"
    original = record.read_bytes(), record.stat().st_mtime_ns

    assert startup.supervise(command, ["--diagnose-startup"], "requirements", "test") == 0
    output = capfd.readouterr().out
    assert "True 1" in output
    assert "passed the core requirements check" in output
    assert (record.read_bytes(), record.stat().st_mtime_ns) == original
    assert not (launch_env / "startup-report.txt").exists()


def test_damaged_record_is_replaced_after_successful_validation(launch_env):
    launch_env.mkdir()
    record = launch_env / "startup-test.json"
    record.write_text('{"fingerprint": ', encoding="utf-8")
    command = [
        sys.executable, "-c",
        "from riemann import startup; startup.begin_child(); startup.window_ready()",
    ]
    assert startup.supervise(command, [], "requirements", "test") == 0
    assert len(json.loads(record.read_text(encoding="utf-8"))["fingerprint"]) == 64
    assert not startup.Validation(record, "requirements", force=False).needed


def test_rebuilding_the_rust_extension_keeps_the_source_requirements(tmp_path, monkeypatch):
    core = tmp_path / "riemann_core"
    core.mkdir()
    extension = core / "riemann_core.abi3.so"
    extension.write_bytes(b"old core")
    monkeypatch.setattr(
        util, "find_spec", lambda name: SimpleNamespace(origin=core / "__init__.py") if name == "riemann_core" else None
    )
    requirements = startup.source_requirements()
    extension.write_bytes(b"rebuilt core")
    assert startup.source_requirements() == requirements
    extension.unlink()
    assert startup.source_requirements() != requirements


def test_exit_without_ready_or_handoff_reports_failure_even_with_status_zero(launch_env):
    assert startup.supervise([sys.executable, "-c", "pass"], [], "requirements", "test") == 1
    assert "exit status 0" in (launch_env / "startup-report.txt").read_text()
    assert not (launch_env / "startup-test.json").exists()


def test_slow_start_can_still_succeed(launch_env, monkeypatch):
    monkeypatch.setattr(startup, "STARTUP_TIMEOUT", 0.01)
    command = [
        sys.executable, "-c",
        "import time; from riemann import startup; startup.begin_child();"
        "time.sleep(0.4); startup.milestone('ready', '[]')",
    ]
    assert startup.supervise(command, [], "requirements", "test") == 0
    assert "still starting" in (launch_env / "startup-report.txt").read_text()
    assert (launch_env / "startup-test.json").is_file()


@pytest.mark.parametrize("target", ["source", "packaged"])
def test_launch_reports_native_failure_with_matching_fingerprint(launch_env, target, tmp_path, monkeypatch):
    if target == "packaged":
        configured = os.environ.get("RIEMANN_TEST_PACKAGED_LAUNCHER")
        if not configured:
            pytest.skip("Set RIEMANN_TEST_PACKAGED_LAUNCHER to test the frozen Linux app")
        launcher = Path(configured).resolve(strict=True)
        command = [str(launcher), "--new-window"]
        cwd = tmp_path
        platform = "xcb"
        expected_error = "could not connect to display"
        monkeypatch.delenv("PYTHONPATH", raising=False)
        monkeypatch.delenv("_RIEMANN_SANITIZED", raising=False)
    else:
        command = [sys.executable, "-m", "riemann", "--new-window"]
        cwd = ROOT
        platform = "riemann-test-unavailable"
        expected_error = f'could not find the qt platform plugin "{platform}"'

    first = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=90, check=False)
    assert first.returncode == 0, first.stderr
    assert "window shown" in first.stdout
    if target == "packaged":
        desktop = Path(os.environ["HOME"]) / ".local/share/applications/Riemann.desktop"
        assert f'Exec="{launcher}" %F' in desktop.read_text(encoding="utf-8")
    record = launch_env / f"startup-{target}.json"
    validated = record.read_bytes()
    modified = record.stat().st_mtime_ns
    repeat = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=90, check=False)
    assert repeat.returncode == 0, repeat.stderr
    assert "window shown" in repeat.stdout
    report = launch_env / "startup-report.txt"
    assert not report.exists()
    env = dict(os.environ, QT_QPA_PLATFORM=platform, DISPLAY="", WAYLAND_DISPLAY="")
    failed = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=90, check=False)
    assert failed.returncode != 0
    assert str(report) in failed.stderr
    diagnosis = report.read_text()
    assert "initializing the Qt display" in diagnosis
    assert expected_error in diagnosis.lower(), diagnosis
    assert record.read_bytes() == validated
    assert record.stat().st_mtime_ns == modified


def test_packaged_launcher_reports_missing_payload(launch_env, tmp_path, monkeypatch):
    builder = runpy.run_path(str(ROOT / "scripts" / "package_linux_launcher.py"))
    package = builder["package"]
    monkeypatch.setitem(package.__globals__, "requirements_digest", lambda _backend: "build digest")
    launcher = tmp_path / "Riemann"
    package(launcher, "nuitka")
    failed = subprocess.run([launcher], capture_output=True, text=True, timeout=10, check=False)
    assert failed.returncode == 1
    assert "could not start the executable" in failed.stderr
    report = launch_env / "startup-report.txt"
    assert "Riemann.bin" in report.read_text()
    assert report.stat().st_mode & 0o777 == 0o600
