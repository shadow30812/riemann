"""
Editing text files in the reader (ui/reader/mixins/text_edit.py) and the
toolbar leaving out commands that don't apply to the file shown.
"""

import os
import stat
import sys
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from riemann.ui.reader.mixins import text_edit
from riemann.ui.reader.mixins.text_edit import editable_reason, read_text, write_text
from riemann.ui.reader.tab import ReaderTab
from riemann.ui.reader.toolbar_layout import HIDDEN


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


@pytest.fixture
def reader(qapp):
    settings = MagicMock()
    settings.return_value.value.side_effect = lambda key, default=None, type=None: default
    with patch("riemann.ui.reader.tab.app_settings", settings), patch(
        "riemann.ui.reader.mixins.appearance.app_settings", settings
    ):
        tab = ReaderTab()
        yield tab
        tab.text_editor.widget.document().setModified(False)
        tab.cleanup()
        tab.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def show(tab, path):
    pages = []
    with patch.object(tab._get_or_create_web_view(), "setHtml", side_effect=pages.append):
        tab.load_document(str(path))
    return pages[-1] if pages else None


def type_over(tab, text):
    editor = tab.text_editor.widget
    editor.selectAll()
    editor.insertPlainText(text)


def placed(tab, key):
    layout = tab.toolbar_layout
    return key not in layout.left_out and layout.effective_places()[key] != HIDDEN


@pytest.mark.parametrize(
    "data",
    [
        "x y\r\nz\r\n\r\n".encode(),
        b"\xef\xbb\xbfprint(1)\n\tq\n",
        b"no newline at the end",
        "café — \U0001f600\n".encode(),
    ],
)
def test_saving_unchanged_text_writes_the_same_bytes(qapp, tmp_path, data):
    path = tmp_path / "file.txt"
    path.write_bytes(data)
    editor = text_edit.TextEditor(QWidget())
    assert editor.open(str(path)) == ""
    write_text(str(path), editor.text(), editor.file.newline, editor.file.bom)
    assert path.read_bytes() == data


@pytest.mark.parametrize(
    ("name", "data", "words"),
    [
        ("latin.txt", "café".encode("latin-1"), "UTF-8"),
        ("mixed.txt", b"a\r\nb\n", "line endings"),
        ("nul.txt", b"a\x00b", "text"),
        ("sep.txt", "a b".encode(), "separators"),
    ],
)
def test_files_that_would_not_save_back_exactly_are_not_editable(tmp_path, name, data, words):
    path = tmp_path / name
    path.write_bytes(data)
    assert words in editable_reason(str(path))


def test_read_only_and_converted_files_are_not_editable(tmp_path):
    locked = tmp_path / "locked.md"
    locked.write_text("# hi\n")
    locked.chmod(stat.S_IRUSR)
    try:
        if not os.access(locked, os.W_OK):
            assert "read-only" in editable_reason(str(locked))
    finally:
        locked.chmod(stat.S_IRUSR | stat.S_IWUSR)
    book = tmp_path / "book.epub"
    book.write_bytes(b"PK\x03\x04")
    assert "isn't a text file" in editable_reason(str(book))


def test_a_failed_write_leaves_the_file_as_it_was(tmp_path):
    path = tmp_path / "keep.txt"
    path.write_text("original\n")
    with patch("os.replace", side_effect=OSError("disk full")), pytest.raises(OSError):
        write_text(str(path), "new text\n")
    assert path.read_text() == "original\n"
    assert os.listdir(tmp_path) == ["keep.txt"]


def test_crlf_files_keep_crlf_after_an_edit(tmp_path):
    path = tmp_path / "win.txt"
    path.write_bytes(b"one\r\ntwo\r\n")
    file = read_text(str(path))
    write_text(str(path), file.text + "three\n", file.newline, file.bom)
    assert path.read_bytes() == b"one\r\ntwo\r\nthree\r\n"


def test_a_text_file_is_edited_saved_and_shown_again(reader, tmp_path):
    path = tmp_path / "notes.md"
    path.write_text("# Old title\n")
    show(reader, path)
    assert placed(reader, "edit_text")
    assert reader.start_text_editing()
    assert reader.text_editing()
    assert reader.stack.currentWidget() is reader.text_editor.widget
    assert not placed(reader, "zoom")
    type_over(reader, "# New title\n")
    assert reader.has_unsaved_page_edits()
    with patch.object(text_edit.TextEditor, "_ask", return_value="save"), patch.object(reader, "show_toast"):
        reader.save_document()
    assert path.read_text() == "# New title\n"
    assert not reader.has_unsaved_page_edits()
    pages = []
    with patch.object(reader.web, "setHtml", side_effect=pages.append):
        assert reader.stop_text_editing()
    assert not reader.text_editing() and reader.stack.currentIndex() == 1
    assert pages and "New title" in pages[-1]
    assert placed(reader, "zoom")


def test_leaving_the_editor_with_changes_asks_and_can_keep_editing(reader, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("one\n")
    show(reader, path)
    reader.start_text_editing()
    type_over(reader, "two\n")
    with patch.object(text_edit.TextEditor, "_ask", return_value=""):
        assert not reader.stop_text_editing()
        assert not reader.resolve_page_edits()
    assert reader.text_editing()
    with patch.object(text_edit.TextEditor, "_ask", return_value="discard"):
        assert reader.stop_text_editing()
    assert path.read_text() == "one\n"


def test_save_asks_before_replacing_a_file_another_app_changed(reader, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("one\n")
    show(reader, path)
    reader.start_text_editing()
    type_over(reader, "mine\n")
    path.write_text("theirs\n")
    os.utime(path, (1, 1))
    with patch.object(text_edit.TextEditor, "_ask", return_value="save"), patch.object(
        QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel
    ) as asked:
        assert not reader.text_editor.save()
    assert asked.called and path.read_text() == "theirs\n"


def test_pdf_tools_are_left_out_for_a_text_page_and_come_back_for_a_pdf(reader, tmp_path):
    import pikepdf

    text = tmp_path / "notes.txt"
    text.write_text("hello")
    show(reader, text)
    for key in ("page", "annotate", "facing", "ocr", "present", "pages", "sign", "export"):
        assert not placed(reader, key), key
    for key in ("search", "notes", "theme", "save", "print", "edit_text"):
        assert placed(reader, key), key

    pdf = tmp_path / "blank.pdf"
    with pikepdf.new() as document:
        document.add_blank_page()
        document.save(pdf)
    reader.load_document(str(pdf))
    reader.load_worker.wait(10000)
    QCoreApplication.processEvents()
    assert reader.current_doc is not None
    for key in ("page", "annotate", "facing", "ocr", "present"):
        assert placed(reader, key), key
        assert reader.toolbar_layout.button(key).isEnabled(), key
    assert not placed(reader, "edit_text")


def test_a_converted_office_file_leaves_out_editing_tools(reader):
    reader.current_doc = object()
    reader.converted_pdf = "/tmp/converted.pdf"
    try:
        left_out = reader.inapplicable_commands()
    finally:
        reader.current_doc = None
        reader.converted_pdf = None
    assert {"annotate", "pages", "sign", "secure_export", "edit_text"} <= left_out
    assert "page" not in left_out and "zoom" not in left_out


def test_the_command_palette_skips_left_out_commands(reader, tmp_path):
    from riemann.ui.command_palette import toolbar_commands

    path = tmp_path / "notes.txt"
    path.write_text("hello")
    show(reader, path)
    titles = {c.title for c in toolbar_commands(reader, "Document")}
    assert "Show Annotation Tools" not in titles
    assert "Edit this text file" in titles


def test_page_keys_move_in_the_editor_instead_of_scrolling_the_reader(reader, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent

    path = tmp_path / "long.txt"
    path.write_text("line\n" * 500)
    show(reader, path)
    reader.start_text_editing()
    for key in (Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
        event = QKeyEvent(QEvent.Type.ShortcutOverride, key, Qt.KeyboardModifier.NoModifier)
        event.ignore()
        QApplication.sendEvent(reader.text_editor.widget, event)
        assert event.isAccepted()


class FakeSettings:
    def __init__(self):
        self.values = {}

    def value(self, key, default=None, type=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def zoom_items(tab):
    return [tab.combo_zoom.itemText(i) for i in range(tab.combo_zoom.count())]


def test_text_pages_use_the_whole_width(qapp):
    from riemann.ui.reader.utils import (
        generate_document_html,
        generate_markdown_html,
        generate_reflow_html,
        generate_text_html,
    )

    for page in (
        generate_markdown_html("# hi", False),
        generate_text_html("x = 1", "a.py", False),
        generate_document_html("<p>book</p>", False),
        generate_reflow_html("page text", False),
    ):
        assert "800px" not in page


def test_a_text_page_zooms_by_size_only_and_leaves_the_pdf_zoom_alone(reader, tmp_path):
    import pikepdf
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent

    from riemann.core.constants import ZoomMode

    reader.settings = FakeSettings()
    reader.zoom_mode = ZoomMode.FIT_WIDTH
    path = tmp_path / "notes.md"
    path.write_text("# hi\n")
    show(reader, path)
    assert zoom_items(reader) == ["50%", "75%", "100%", "125%", "150%", "200%"]
    assert reader.combo_zoom.currentText() == "100%"
    reader.zoom_step(1.25)
    assert reader.web.zoomFactor() == pytest.approx(1.25)
    assert reader.combo_zoom.currentText() == "125%"
    reader.apply_zoom_string("Fit Width")
    assert reader.web.zoomFactor() == pytest.approx(1.25)
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier))
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_R, Qt.KeyboardModifier.NoModifier))
    assert reader.stack.currentIndex() == 1
    assert reader.zoom_mode == ZoomMode.FIT_WIDTH
    assert "zoomMode" not in reader.settings.values

    pdf = tmp_path / "blank.pdf"
    with pikepdf.new() as document:
        document.add_blank_page()
        document.save(pdf)
    reader.load_document(str(pdf))
    reader.load_worker.wait(10000)
    QCoreApplication.processEvents()
    assert zoom_items(reader)[:3] == ["Auto Fit", "Fit Width", "Fit Height"]
    assert reader.zoom_mode == ZoomMode.FIT_WIDTH


def test_f_toggles_full_screen_on_a_text_page(reader, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent

    path = tmp_path / "page.md"
    path.write_text("# hi\n")
    show(reader, path)
    reader.toggle_reader_fullscreen = MagicMock()
    reader.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F, Qt.KeyboardModifier.NoModifier))
    reader.toggle_reader_fullscreen.assert_called_once()
