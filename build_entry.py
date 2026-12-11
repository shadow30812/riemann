"""
Entry point script for the frozen (Nuitka or PyInstaller) application.

This script acts as the bootstrap loader for the Riemann application when
packaged as a standalone executable. It imports the main run function
from the application package and executes it.

Started with --riemann-render-process (riemann.core.render_process.CHILD_FLAG)
it becomes a page-render child, with --riemann-convert
(riemann.core.convert_process.CHILD_FLAG) a document converter, and with
--riemann-ai-sidecar (riemann.core.ai_engine.SERVER_FLAG) the AI search
engine. None of them loads Qt, so those checks come before the Qt setup below.

On Linux, a folder on LD_LIBRARY_PATH that holds another Qt 6 (some
engineering tools put theirs there) makes the dynamic loader pick its
libraries over the bundled ones, and Riemann fails to start. Such folders are
dropped and the process starts itself again once, which only an environment
variable set before launch can achieve.

The Windows build has no console, so a crash during startup used to vanish
without a trace. Startup errors and native crashes are now written to
crash.log in the app's data folder (%LOCALAPPDATA%\\Riemann on Windows,
~/.local/share/Riemann on Linux), and on Windows a message box says where.
The Linux launcher captures native startup traces in its own report until
the window responds, then build_entry resumes writing native crashes here.
"""

import faulthandler
import os
import sys
import traceback


def _log_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    path = os.path.join(base, "Riemann")
    os.makedirs(path, exist_ok=True)
    return path


try:
    _CRASH_LOG = os.path.join(_log_dir(), "crash.log")
    # Append: a second launch that hands its files to the running window must not
    # wipe what the first one wrote.
    _crash_file = open(_CRASH_LOG, "a", encoding="utf-8")
    faulthandler.enable(_crash_file)  # segfaults and aborts in Qt or the Rust core
except OSError:
    _CRASH_LOG, _crash_file = None, None


if len(sys.argv) > 1 and sys.argv[1] == "--riemann-render-process":
    from riemann.core.render_process import serve

    serve()
    sys.exit(0)

if len(sys.argv) > 1 and sys.argv[1] == "--riemann-convert":
    from riemann.core.convert_process import serve as serve_convert

    sys.exit(serve_convert(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "--riemann-ai-sidecar":
    from riemann.core.ai_server import main as serve_ai

    serve_ai()
    sys.exit(0)


def _report_crash() -> None:
    text = traceback.format_exc()
    try:
        sys.stderr.write(text)
    except Exception:
        pass
    if _crash_file:
        _crash_file.write(text)
        _crash_file.flush()
    if sys.platform == "win32":
        try:
            import ctypes

            where = f"\n\nDetails were saved to:\n{_CRASH_LOG}" if _CRASH_LOG else ""
            last = text.strip().splitlines()[-1] if text.strip() else "Unknown error"
            ctypes.windll.user32.MessageBoxW(None, f"Riemann failed to start.\n\n{last}{where}", "Riemann", 0x10)
        except Exception:
            pass


def _foreign_qt_dirs(paths: list) -> list:
    """The LD_LIBRARY_PATH folders that hold a Qt 6 other than the one bundled with Riemann."""
    own = os.path.dirname(os.path.abspath(__file__))
    return [p for p in paths if p and not os.path.abspath(p).startswith(own) and os.path.exists(os.path.join(p, "libQt6Core.so.6"))]


if sys.platform.startswith("linux") and "_RIEMANN_SANITIZED" not in os.environ:
    _ld_parts = os.environ.get("LD_LIBRARY_PATH", "").split(":")
    _foreign = _foreign_qt_dirs(_ld_parts)
    if _foreign:
        _clean_parts = [p for p in _ld_parts if p and p not in _foreign]
        if _clean_parts:
            os.environ["LD_LIBRARY_PATH"] = ":".join(_clean_parts)
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)
        os.environ["_RIEMANN_SANITIZED"] = "1"
        try:
            _exe = os.environ.get("NUITKA_ONEFILE_BINARY") or sys.executable
            if not os.path.exists(_exe) and os.path.exists("/proc/self/exe"):
                _exe = "/proc/self/exe"
            if os.path.exists(_exe):
                os.execv(_exe, sys.argv if sys.argv else [_exe])
        except Exception:
            pass

    # Ensure PySide6/Qt/lib points to onefile root so any Qt library lookups resolve
    _this_dir = os.path.dirname(os.path.abspath(__file__))
    _qt_dir = os.path.join(_this_dir, "PySide6", "Qt")
    _qt_lib = os.path.join(_qt_dir, "lib")
    if not os.path.exists(_qt_lib):
        try:
            os.makedirs(_qt_dir, exist_ok=True)
            os.symlink(_this_dir, _qt_lib)
        except Exception:
            pass
        else:
            # The link points back at the unpack folder. Nuitka's onefile cleanup
            # follows links, so the loop made it give up part way and every launch
            # left about 1 GB behind in /tmp. Remove it before the bootstrap cleans up.
            import atexit

            def _drop_qt_lib_link(path=_qt_lib):
                try:
                    os.unlink(path)
                except OSError:
                    pass

            atexit.register(_drop_qt_lib_link)

    # Ensure QT_PLUGIN_PATH points to Nuitka's extracted plugins
    _plugins_dir = os.path.join(_this_dir, "PySide6", "qt-plugins")
    if os.path.exists(_plugins_dir):
        os.environ["QT_PLUGIN_PATH"] = _plugins_dir

    try:
        # Explicitly import QtDBus so Nuitka bundles libQt6DBus.so.6 on Linux
        import PySide6.QtDBus  # noqa: F401
    except ImportError:
        pass


if __name__ == "__main__":
    try:
        if sys.platform.startswith("linux"):
            from riemann.startup import begin_child

            begin_child(_crash_file)
        from riemann.app import run

        run()
    except SystemExit:
        raise
    except BaseException:
        _report_crash()
        sys.exit(1)
