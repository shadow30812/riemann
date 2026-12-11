"""Build the Qt-free Linux launcher beside the one-file application payload.

The launcher is a zipapp with a build-time digest of the core requirements,
not the application executable. Changes to unrelated app code keep the digest.
It uses the system Python 3 and can report an error even if the payload cannot
be executed. PyInstaller initially writes Riemann and Nuitka writes Riemann.bin.
"""

import hashlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import tomllib
import zipapp
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "python-app" / "riemann"


def requirements_digest(backend):
    qt = Path(importlib.util.find_spec("PySide6").origin).parent / "Qt"
    files = [
        *qt.glob("lib/libQt6*.so.6"),
        *qt.glob("plugins/platforms/*.so"),
        *qt.glob("plugins/wayland-*/*.so"),
        ROOT / "libs" / "libpdfium.so",
    ]
    with (ROOT / "Cargo.lock").open("rb") as lock:
        pdfium = next(entry for entry in tomllib.load(lock)["package"] if entry["name"] == "pdfium-render")
    with (ROOT / "rust-core" / "Cargo.toml").open("rb") as manifest:
        binding = tomllib.load(manifest)["dependencies"]
    requirements = {
        "backend": backend,
        "python": sys.version,
        "build_libc": os.confstr("CS_GNU_LIBC_VERSION") if "CS_GNU_LIBC_VERSION" in os.confstr_names else None,
        "pyside": importlib.metadata.version("PySide6"),
        "shiboken": importlib.metadata.version("shiboken6"),
        "pdfium-render": pdfium["version"],
        "pdfium-bindings": binding["pdfium-render"],
        "python-abi": binding["pyo3"],
        "libraries": {},
    }
    for path in files:
        name = str(path.relative_to(qt)) if path.is_relative_to(qt) else path.name
        with path.open("rb") as library:
            requirements["libraries"][name] = hashlib.file_digest(library, "sha256").hexdigest()
    return hashlib.sha256(json.dumps(requirements, sort_keys=True).encode("utf-8")).hexdigest()


def package(launcher, backend):
    digest = requirements_digest(backend)
    with tempfile.TemporaryDirectory(dir=launcher.parent) as directory:
        staging = Path(directory) / "launcher"
        core = staging / "riemann" / "core"
        core.mkdir(parents=True)
        (core / "__init__.py").touch()
        (core.parent / "__init__.py").touch()
        shutil.copyfile(PACKAGE / "core" / "storage.py", core / "storage.py")
        shutil.copyfile(PACKAGE / "startup.py", core.parent / "startup.py")
        (staging / "__main__.py").write_text(
            f"from riemann.startup import packaged_main\nraise SystemExit(packaged_main({digest!r}))\n",
            encoding="utf-8",
        )
        archive = staging.parent / launcher.name
        zipapp.create_archive(staging, archive, interpreter="/usr/bin/env python3")
        if backend == "pyinstaller":
            os.replace(launcher, launcher.with_name(launcher.name + ".bin"))
        os.replace(archive, launcher)


if __name__ == "__main__":
    package(Path(sys.argv[1]), sys.argv[2])
