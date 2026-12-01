"""
The folder view (ui/explorer.py, FileExplorerPanel): hidden files and folders
are left out until the eye button shows them, and the choice is remembered.
"""

import sys
import time

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from riemann.core.settings import SHOW_HIDDEN_FILES_KEY, app_settings
from riemann.ui.explorer import FileExplorerPanel


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


@pytest.fixture(autouse=True)
def forget_choice():
    app_settings().remove(SHOW_HIDDEN_FILES_KEY)
    yield
    app_settings().remove(SHOW_HIDDEN_FILES_KEY)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "shown.txt").write_text("a", encoding="utf-8")
    (tmp_path / ".secret").write_text("b", encoding="utf-8")
    (tmp_path / ".config").mkdir()
    return tmp_path


def _names(panel, expected_count, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        QCoreApplication.processEvents()
        root = panel.tree.rootIndex()
        names = sorted(panel.proxy.index(row, 0, root).data() for row in range(panel.proxy.rowCount(root)))
        if len(names) == expected_count or time.monotonic() > deadline:
            return names
        time.sleep(0.02)


def test_hidden_entries_are_left_out_until_the_eye_button_shows_them(qapp, qtbot, folder):
    panel = FileExplorerPanel()
    qtbot.addWidget(panel)
    panel.set_path(str(folder))
    assert _names(panel, 1) == ["shown.txt"]
    assert panel.btn_hidden.toolTip() == "Show hidden files and folders"

    panel.btn_hidden.click()
    assert _names(panel, 3) == [".config", ".secret", "shown.txt"]
    assert panel.btn_hidden.toolTip() == "Hide hidden files and folders"
    assert app_settings().value(SHOW_HIDDEN_FILES_KEY, False, type=bool) is True

    panel.btn_hidden.click()
    assert _names(panel, 1) == ["shown.txt"]
    assert app_settings().value(SHOW_HIDDEN_FILES_KEY, True, type=bool) is False


def test_a_new_folder_view_remembers_the_choice(qapp, qtbot, folder):
    app_settings().setValue(SHOW_HIDDEN_FILES_KEY, True)
    panel = FileExplorerPanel()
    qtbot.addWidget(panel)
    panel.set_path(str(folder))
    assert panel.btn_hidden.isChecked()
    assert _names(panel, 3) == [".config", ".secret", "shown.txt"]

    panel.set_show_hidden(False)
    assert not panel.btn_hidden.isChecked()
    assert _names(panel, 1) == ["shown.txt"]
