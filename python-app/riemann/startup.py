"""Linux launch supervisor, shared by python -m riemann and the packaged launcher.

The GUI child writes token-tagged milestones to stderr, so even an abort in Qt
or the one-file unpacker has a diagnosis. Startup capture ends at the first
event-loop turn or an accepted single-instance handoff. Normal stderr is
forwarded throughout. Only the GUI process consumes the launch token.

The cache holds one successful SHA-256 fingerprint per launch type. Its inputs
are the device, OS, core requirements and metadata for system libraries loaded
during validation. Hits need no Qt imports, dependency probes or cache writes.
The fingerprint detects changes in local inputs and is not an attestation.
"""

import os
import sys

TOKEN_ENV = "RIEMANN_STARTUP_TOKEN"
_VALIDATE = "RIEMANN_STARTUP_VALIDATE"
STARTUP_TIMEOUT = 45
_CAPTURE_LIMIT = 16_384
_token = ""
_validate = False
_crash_file = None

_SYSTEM_LIBRARIES = (
    "ld-linux", "ld-musl", "libc.so", "libc.musl", "libm.so", "libstdc++", "libgcc_s", "libatomic",
    "libglib", "libgobject", "libdbus", "libX11", "libXext", "libXrender", "libXi.", "libxcb",
    "libxkbcommon", "libwayland", "libEGL", "libGL.so", "libfontconfig", "libfreetype", "libpdfium",
)


def begin_child(crash_file=None):
    global _token, _validate, _crash_file
    _token = os.environ.pop(TOKEN_ENV, "")
    _validate = os.environ.pop(_VALIDATE, "") == "1"
    if _token:
        import faulthandler

        _crash_file = crash_file
        faulthandler.enable()
        milestone("imports")


def milestone(stage, detail=""):
    if _token:
        try:
            os.write(2, f"\n{_token} {stage} {detail}\n".encode())
        except OSError:
            pass
        if stage == "ready" and _crash_file is not None:
            import faulthandler

            faulthandler.enable(_crash_file)


def active():
    return bool(_token)


def validate_core():
    if not _validate:
        return
    milestone("requirements")
    try:
        import riemann_core

        riemann_core.PdfEngine()
    except Exception as error:
        milestone("requirements-failed")
        print(f"PDF engine validation failed: {error}", file=sys.stderr, flush=True)


def window_ready():
    if not _validate:
        milestone("ready")
        return
    import json

    libraries = set()
    try:
        with open("/proc/self/maps", encoding="utf-8", errors="replace") as maps:
            for line in maps:
                fields = line.rstrip("\n").split(maxsplit=5)
                if len(fields) != 6:
                    continue
                path = fields[5].removesuffix(" (deleted)")
                directory, name = os.path.split(path)
                if not path.startswith(("/lib/", "/lib64/", "/usr/lib/", "/usr/lib64/")):
                    continue
                if not name.startswith(_SYSTEM_LIBRARIES):
                    continue
                libraries.add(path)
                stem, separator, version = name.partition(".so.")
                soname = os.path.join(directory, stem + separator + version.partition(".")[0])
                if separator and os.path.islink(soname):
                    libraries.add(soname)
    except OSError:
        pass
    milestone("ready", json.dumps(sorted(libraries)))


def file_identity(path):
    try:
        info = os.stat(path)
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    except OSError:
        return None


def source_requirements():
    from importlib.util import find_spec

    qt = find_spec("PySide6")
    shiboken = find_spec("shiboken6")
    core = find_spec("riemann_core")
    qt_dir = os.path.dirname(qt.origin) if qt and qt.origin else ""
    qt_files = [
        "QtCore.abi3.so", "QtGui.abi3.so", "QtWebEngineCore.abi3.so",
        "Qt/lib/libQt6Core.so.6", "Qt/lib/libQt6Gui.so.6", "Qt/lib/libQt6WebEngineCore.so.6",
        "Qt/plugins/platforms/libqxcb.so", "Qt/plugins/platforms/libqwayland.so",
        "Qt/plugins/platforms/libqoffscreen.so",
    ]
    files = [os.path.join(qt_dir, name) for name in qt_files] if qt_dir else []
    if shiboken and shiboken.origin:
        files.append(os.path.join(os.path.dirname(shiboken.origin), "Shiboken.abi3.so"))
    core_abi = None
    if core and core.origin:
        extension = os.path.join(os.path.dirname(core.origin), "riemann_core.abi3.so")
        core_abi = os.path.basename(core.origin), os.path.isfile(extension)
    for directory in (os.environ.get("RIEMANN_PDFIUM_DIR"), ".", "libs", "../libs"):
        if directory:
            files.append(os.path.join(directory, "libpdfium.so"))
    return [sys.version, core_abi, source_native_requirements(), *(file_identity(path) for path in files)]


def source_native_requirements():
    import tomllib

    manifest = os.path.join(os.path.dirname(__file__), "..", "..", "rust-core", "Cargo.toml")
    try:
        with open(manifest, "rb") as file:
            dependencies = tomllib.load(file).get("dependencies", {})
    except (OSError, ValueError):
        return None
    return [dependencies.get("pdfium-render"), dependencies.get("pyo3")]


def _read_first(*paths):
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as file:
                contents = file.read(16_384).strip()
            if contents:
                return contents
        except OSError:
            pass
    return ""


def _machine():
    host = os.uname()
    device = _read_first("/etc/machine-id", "/var/lib/dbus/machine-id", "/sys/class/dmi/id/product_uuid")
    release = _read_first("/etc/os-release", "/usr/lib/os-release")
    return device, release, host.release, host.version, host.machine


class Validation:
    def __init__(self, path, requirements, force):
        self.path = os.fspath(path)
        self.requirements = requirements
        self.force = force
        self.machine = _machine()
        previous = self._load()
        self.needed = force or not self.machine[0] or previous.get("fingerprint") != self._fingerprint(
            previous.get("libraries", ())
        )

    def _load(self):
        import json

        try:
            with open(self.path, encoding="utf-8") as file:
                record = json.loads(file.read(65_536))
            if isinstance(record, dict) and isinstance(record.get("libraries"), list) and all(
                isinstance(path, str) for path in record["libraries"]
            ):
                return record
        except (OSError, ValueError):
            pass
        return {}

    def _fingerprint(self, libraries):
        import hashlib
        import json

        inputs = [1, self.machine, self.requirements, [(path, file_identity(path)) for path in libraries]]
        return hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def save(self, libraries):
        import fcntl

        from riemann.core.storage import write_json_atomic

        if not self.machine[0] or self.machine != _machine():
            return
        record = {"fingerprint": self._fingerprint(libraries), "libraries": libraries}
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".lock", "a", encoding="utf-8") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                previous = self._load()
                if previous.get("fingerprint") == self._fingerprint(previous.get("libraries", ())):
                    return
                write_json_atomic(self.path, record)
        except OSError as error:
            print(f"Riemann could not save startup validation: {error}", file=sys.stderr)


def _next_step(output):
    if "cannot open shared object file" in output or "symbol lookup error" in output:
        return "Check the named shared library and any custom library paths shown in the error."
    if "could not connect to display" in output.lower() or "failed to create wl_display" in output.lower():
        return "Launch Riemann from a working X11 or Wayland desktop session."
    if "platform plugin" in output.lower():
        return "Check the Qt platform plugin named below and its native dependencies."
    if "PDF engine validation failed" in output:
        return "Check that the PDFium library shipped with Riemann is present and can load."
    return "Use the startup stage and error output below to troubleshoot."


def _report(folder, machine, stage, status, errors):
    import shutil
    import subprocess
    import tempfile
    from time import gmtime, strftime

    from riemann.core.storage import write_text_atomic

    path = os.path.join(folder, "startup-report.txt")
    output = errors.decode("utf-8", errors="replace").strip()
    distro = next(
        (line.partition("=")[2].strip('"') for line in machine[1].splitlines() if line.startswith("PRETTY_NAME=")),
        "Linux",
    )
    report = (
        f"Riemann Linux startup • {strftime('%Y-%m-%d %H:%M:%S UTC', gmtime())}\n"
        f"{distro} ({machine[4]}), kernel {machine[2]}\n"
        f"{status}\nLast stage: {stage}\n"
        f"{_next_step(output)}\n\n{output}\n"
    )
    try:
        write_text_atomic(path, report)
    except OSError:
        try:
            path = os.path.join(tempfile.mkdtemp(prefix="riemann-startup-"), "startup-report.txt")
            write_text_atomic(path, report)
        except OSError:
            print(report, file=sys.stderr)
            return
    message = f"{status} Report: {path}"
    print(message, file=sys.stderr, flush=True)
    notify = shutil.which("notify-send")
    if notify and os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        try:
            subprocess.Popen(
                [notify, "--app-name=Riemann", "Riemann startup", message],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


class Startup:
    def __init__(self, folder, validation, token):
        self.folder = folder
        self.validation = validation
        self.prefix = token.encode("ascii") + b" "
        self.stage = "starting the executable"
        self.finished = False
        self.failed = False
        self.errors = bytearray()

    def line(self, line):
        if self.finished or not line.startswith(self.prefix):
            if not self.finished:
                self.errors.extend(line)
                del self.errors[:-_CAPTURE_LIMIT]
            if line.strip() or self.finished:
                try:
                    os.write(2, line)
                except OSError:
                    pass
            return

        stage, _, detail = line[len(self.prefix):].rstrip(b"\n").partition(b" ")
        if stage == b"handoff":
            self.finished = True
            if self.validation.force:
                print("Riemann is already running. Use --new-window with --diagnose-startup to check a fresh launch.")
        elif stage == b"ready":
            self.finished = True
            if self.failed:
                self.report("Riemann opened with a core dependency failure.")
            elif self.validation.needed and detail:
                import json

                self.validation.save(json.loads(detail))
                if self.validation.force:
                    print("Riemann opened and passed the core requirements check.")
        elif stage == b"requirements-failed":
            self.failed = True
        else:
            self.stage = {
                b"imports": "loading application modules",
                b"qt": "initializing the Qt display",
                b"window": "opening the main window",
                b"requirements": "checking the PDF engine",
            }.get(stage, self.stage)

    def report(self, status):
        _report(self.folder, self.validation.machine, self.stage, status, self.errors)


def _watch(child, startup):
    import selectors
    import time

    deadline = time.monotonic() + STARTUP_TIMEOUT
    pending = b""
    drained = 0
    with selectors.DefaultSelector() as ready:
        ready.register(child.stderr, selectors.EVENT_READ)
        while True:
            status = child.poll()
            if ready.select(0 if status is not None else 0.25):
                chunk = os.read(child.stderr.fileno(), 8192)
                if chunk:
                    lines = (pending + chunk).split(b"\n")
                    pending = lines.pop()
                    for line in lines:
                        startup.line(line + b"\n")
                    if len(pending) > _CAPTURE_LIMIT:
                        startup.line(pending)
                        pending = b""
                    if status is not None:
                        drained += len(chunk)
                        if drained >= 1024 * 1024:
                            break
                else:
                    ready.unregister(child.stderr)
            elif status is not None:
                break
            if deadline is not None and not startup.finished and time.monotonic() >= deadline:
                startup.report("Riemann is still starting.")
                deadline = None
        if pending:
            startup.line(pending)
    return child.wait()


def supervise(command, args, requirements, launch_type, **launch_env):
    import signal
    import subprocess

    force = "--diagnose-startup" in args
    args = [arg for arg in args if arg != "--diagnose-startup"]
    base = os.environ.get("XDG_CACHE_HOME", "")
    if not os.path.isabs(base):
        base = os.path.expanduser("~/.cache")
    folder = os.path.join(base, "Riemann")
    validation = Validation(os.path.join(folder, f"startup-{launch_type}.json"), requirements, force)
    token = os.urandom(16).hex()
    startup = Startup(folder, validation, token)
    environment = dict(os.environ, **launch_env)
    environment.update({TOKEN_ENV: token, _VALIDATE: "1" if validation.needed else "0"})
    if force:
        environment["QT_DEBUG_PLUGINS"] = "1"
    try:
        child = subprocess.Popen([*command, *args], stderr=subprocess.PIPE, env=environment)
    except OSError as error:
        startup.errors.extend(str(error).encode("utf-8", errors="replace"))
        startup.report("Riemann could not start the executable.")
        return 1

    cancelled = False

    def relay(signum, _frame):
        nonlocal cancelled
        cancelled = True
        try:
            child.send_signal(signum)
        except ProcessLookupError:
            pass

    handlers = {signum: signal.signal(signum, relay) for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)}
    try:
        with child.stderr:
            status = _watch(child, startup)
    finally:
        for signum, handler in handlers.items():
            signal.signal(signum, handler)
    if not startup.finished and not cancelled:
        detail = f"signal {-status}" if status < 0 else f"exit status {status}"
        startup.report(f"Riemann exited before its window responded ({detail}).")
        if status == 0:
            return 1
    return 128 - status if status < 0 else status


def packaged_main(requirements):
    launcher = os.path.realpath(sys.argv[0])
    binary = launcher + ".bin"
    child_flags = {"--riemann-render-process", "--riemann-convert", "--riemann-ai-sidecar"}
    if not sys.platform.startswith("linux") or child_flags.intersection(sys.argv[1:2]):
        os.execv(binary, [binary, *sys.argv[1:]])
    return supervise([binary], sys.argv[1:], requirements, "packaged", RIEMANN_DESKTOP_LAUNCHER=launcher)
