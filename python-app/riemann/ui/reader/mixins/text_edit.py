"""
Editing a text file (plain text, Markdown, code) in the reader.

A text document is shown as a rendered page in the web view (document.py).
TextEditor is the plain-text view of the same file, which the Edit text button
switches to: a QPlainTextEdit in a monospaced font. When editing ends, the page
is rendered again from the file.

Only files that can be written back exactly are editable (editable_reason):
UTF-8 text (a byte-order mark is kept) without NUL bytes, at most EDIT_LIMIT
bytes, that the person may write. E-books and Office files are shown through
a converter and are not text on disk, so they are never editable. Line endings
stay as the file had them, so a file that mixes them, or holds U+2028 or
U+2029 (which the editor turns into line breaks), is not editable. The text is
taken with toRawText: toPlainText would turn non-breaking spaces into spaces.

Save asks first, like the table view: Save replaces the file, Save As writes
another one, which the tab then shows. The text goes to a temporary file in
the same folder that then replaces the original (os.replace), with the
original's permission bits, so a failed write leaves the file as it was. When
another app changed the file after it was opened, Save asks again before
replacing it.

The reader's Page Up and Page Down shortcuts scroll its page view, and a
shortcut wins over the focused widget unless the widget claims the key, which
QPlainTextEdit doesn't do for those two; the editor claims them so they move
its cursor.

Code is coloured as it is typed (CodeHighlighter), with the same kinds and
theme colours as the page (core/syntax.py, palette.syntax_colours). The whole
text is tokenized again HIGHLIGHT_DELAY_MS after typing stops, since a
comment or string opened on one line changes the lines after it; until then
an edited line keeps the colours it had. Each line holds its spans as block
user data. Texts over HIGHLIGHT_EDIT_LIMIT characters stay plain. Applying
colours makes the document report a change too, which must not start
another pass, so changes during a pass are ignored.

TextEditor gets its parent widget and reports through signals:
modified_changed(bool), saved(path) and toast(str).
"""

import os
import tempfile
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontDatabase, QSyntaxHighlighter, QTextBlockUserData, QTextCharFormat, QTextDocument
from PySide6.QtWidgets import QFileDialog, QMessageBox, QPlainTextEdit, QWidget

from ....core import syntax
from ....core.doctypes import document_kind
from ....core.settings import app_settings, get_dialog_directory, save_last_directory
from ...palette import menu_style, qcolor, scrollbar_style, syntax_colours

EDIT_LIMIT = 5 * 1024 * 1024
EDITABLE_KINDS = ("markdown", "text", "table")
BOM = b"\xef\xbb\xbf"
HIGHLIGHT_EDIT_LIMIT = 512 * 1024
HIGHLIGHT_DELAY_MS = 250


@dataclass
class TextFile:
    text: str
    newline: str
    bom: bool
    mtime: float | None


def editable_reason(path: str) -> str:
    """Why path can't be edited as text, or "" when it can."""
    name = os.path.basename(path)
    if not path or not os.path.isfile(path):
        return f"{name or 'This file'} is no longer there."
    if document_kind(path) not in EDITABLE_KINDS:
        return f"{name} isn't a text file."
    try:
        size = os.path.getsize(path)
    except OSError:
        return f"{name} can't be read."
    if size > EDIT_LIMIT:
        return f"{name} is over {EDIT_LIMIT // (1024 * 1024)} MB, too big to edit here."
    if not os.access(path, os.W_OK):
        return f"{name} is read-only."
    try:
        read_text(path)
    except (OSError, ValueError) as e:
        return str(e)
    return ""


def read_text(path: str) -> TextFile:
    """Reads path for editing; ValueError when it isn't UTF-8 text that would be written back unchanged."""
    with open(path, "rb") as f:
        data = f.read(EDIT_LIMIT + 1)
    name = os.path.basename(path)
    if len(data) > EDIT_LIMIT:
        raise ValueError(f"{name} is too big to edit here.")
    bom = data.startswith(BOM)
    if bom:
        data = data[len(BOM):]
    if b"\x00" in data:
        raise ValueError(f"{name} holds binary data.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{name} isn't UTF-8 text, so saving it could change characters.") from None
    crlf = text.count("\r\n")
    if text.count("\r") != crlf or (crlf and text.count("\n") != crlf):
        raise ValueError(f"{name} mixes line endings, which saving would change.")
    if "\u2028" in text or "\u2029" in text:
        raise ValueError(f"{name} holds Unicode line separators, which saving would change.")
    newline = "\r\n" if crlf else "\n"
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    return TextFile(text.replace("\r\n", "\n"), newline, bom, mtime)


def write_text(path: str, text: str, newline: str = "\n", bom: bool = False) -> None:
    """Replaces path with text in one step; the old file stays if writing fails."""
    data = (BOM if bom else b"") + text.replace("\n", newline).encode("utf-8")
    folder = os.path.dirname(os.path.abspath(path))
    handle, temp = tempfile.mkstemp(prefix=".riemann-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            os.chmod(temp, os.stat(path).st_mode & 0o7777)
        os.replace(temp, path)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


class _BlockSpans(QTextBlockUserData):
    def __init__(self, spans: list) -> None:
        super().__init__()
        self.spans = spans


class CodeHighlighter(QSyntaxHighlighter):
    def __init__(self, document: QTextDocument) -> None:
        super().__init__(document)
        self.path = ""
        self._formats: dict = {}
        self._busy = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(HIGHLIGHT_DELAY_MS)
        self._timer.timeout.connect(self.refresh)
        document.contentsChange.connect(self._changed)

    def set_colours(self, colours: dict) -> None:
        self._formats = {}
        for kind, colour in colours.items():
            fmt = QTextCharFormat()
            fmt.setForeground(qcolor(colour))
            if kind == "comment":
                fmt.setFontItalic(True)
            elif kind == "keyword":
                fmt.setFontWeight(QFont.Weight.DemiBold)
            self._formats[kind] = fmt
        self._apply()

    def _changed(self, position: int, removed: int, added: int) -> None:
        if not self._busy and self.path:
            self._timer.start()

    def refresh(self) -> None:
        """Tokenizes the whole text again and recolours it."""
        self._timer.stop()
        doc = self.document()
        text = doc.toRawText().replace("\u2029", "\n")
        spans = syntax.spans(text, self.path) if self.path and len(text) <= HIGHLIGHT_EDIT_LIMIT else []
        i = 0
        block = doc.begin()
        while block.isValid():
            start = block.position()
            end = start + block.length()
            while i < len(spans) and spans[i][0] + spans[i][1] <= start:
                i += 1
            own = []
            k = i
            while k < len(spans) and spans[k][0] < end:
                s, length, kind = spans[k]
                first = max(s, start)
                own.append((first - start, min(s + length, end) - first, kind))
                k += 1
            block.setUserData(_BlockSpans(own))
            block = block.next()
        self._apply()

    def _apply(self) -> None:
        self._busy = True
        try:
            self.rehighlight()
        finally:
            self._busy = False

    def highlightBlock(self, text: str) -> None:
        data = self.currentBlockUserData()
        if not isinstance(data, _BlockSpans):
            return
        size = len(text)
        for start, length, kind in data.spans:
            fmt = self._formats.get(kind)
            if fmt is not None and start < size:
                self.setFormat(start, min(length, size - start), fmt)


class TextEditor(QObject):
    modified_changed = Signal(bool)
    saved = Signal(str)
    toast = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._parent = parent
        self.path = ""
        self.file: TextFile | None = None
        self.widget = QPlainTextEdit(parent)
        self.widget.setObjectName("textEditor")
        self.widget.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.widget.setTabChangesFocus(False)
        self.widget.modificationChanged.connect(self.modified_changed)
        self.widget.installEventFilter(self)
        self.highlighter = CodeHighlighter(self.widget.document())
        self.widget.hide()

    def eventFilter(self, obj, event) -> bool:
        if (
            obj is self.widget
            and event.type() == QEvent.Type.ShortcutOverride
            and event.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)
        ):
            event.accept()
        return False

    @property
    def modified(self) -> bool:
        return self.file is not None and self.widget.document().isModified()

    def text(self) -> str:
        return self.widget.document().toRawText().replace("\u2029", "\n")

    def open(self, path: str) -> str:
        """Loads path into the editor; returns why it can't be edited, or ""."""
        reason = editable_reason(path)
        if reason:
            return reason
        try:
            self.file = read_text(path)
        except (OSError, ValueError) as e:
            return str(e)
        self.path = path
        self.highlighter.path = path
        self.widget.setPlainText(self.file.text)
        self.widget.document().setModified(False)
        self.highlighter.refresh()
        return ""

    def close(self) -> None:
        """Forgets the file without asking; edits not saved are dropped."""
        self.file = None
        self.path = ""
        self.highlighter.path = ""
        self.widget.clear()
        self.widget.document().setModified(False)

    def apply_theme(self, t: dict) -> None:
        self.widget.setStyleSheet(
            f"QPlainTextEdit#textEditor {{ background: {t['surface']}; color: {t['text']}; border: none;"
            f" padding: 12px 16px; selection-background-color: {t['accent']};"
            f" selection-color: {t['accent_text']}; }}" + scrollbar_style(t) + menu_style(t)
        )
        self.highlighter.set_colours(syntax_colours(t))

    def _ask(self, closing: bool) -> str:
        name = os.path.basename(self.path)
        box = QMessageBox(self._parent)
        box.setWindowTitle("Save changes")
        box.setIcon(QMessageBox.Icon.Question)
        if closing:
            box.setText(f"{name} has changes that aren't saved. Save them? Saving replaces the file.")
        else:
            box.setText(f"Save your changes to {name}? This replaces the file.")
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        save_as = box.addButton("Save As…", QMessageBox.ButtonRole.ActionRole)
        discard = box.addButton("Don't Save", QMessageBox.ButtonRole.DestructiveRole) if closing else None
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(save)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save:
            return "save"
        if clicked is save_as:
            return "save_as"
        if discard is not None and clicked is discard:
            return "discard"
        return ""

    def save(self) -> bool:
        """Asks, then writes the changes; True when they were saved."""
        if self.file is None:
            return False
        if not self.modified:
            self.toast.emit("There are no changes to save")
            return False
        return self._save_as_chosen(self._ask(closing=False))

    def resolve(self) -> bool:
        """Before the text is dropped: asks about changes not saved; False when the person cancelled."""
        if not self.modified:
            return True
        choice = self._ask(closing=True)
        if choice == "discard":
            self.widget.document().setModified(False)
            return True
        return self._save_as_chosen(choice)

    def _save_as_chosen(self, choice: str) -> bool:
        if choice == "save":
            return self._write(self.path)
        if choice == "save_as":
            settings = app_settings()
            suffix = os.path.splitext(self.path)[1]
            path, _ = QFileDialog.getSaveFileName(
                self._parent,
                "Save As",
                os.path.join(get_dialog_directory(settings), os.path.basename(self.path)),
                f"Text (*{suffix})" if suffix else "",
            )
            if not path:
                return False
            save_last_directory(settings, path)
            return self._write(path)
        return False

    def _changed_elsewhere(self) -> bool:
        if self.file is None or self.file.mtime is None:
            return False
        try:
            return os.path.getmtime(self.path) != self.file.mtime
        except OSError:
            return False

    def _write(self, path: str) -> bool:
        file = self.file
        name = os.path.basename(path)
        if path == self.path and self._changed_elsewhere():
            answer = QMessageBox.question(
                self._parent,
                "Save changes",
                f"{name} was changed by another app since it was opened. Replace it with your version?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        try:
            write_text(path, self.text(), file.newline, file.bom)
        except OSError as e:
            QMessageBox.warning(self._parent, "Save changes", f"Could not save {name}:\n{e}")
            return False
        try:
            file.mtime = os.path.getmtime(path)
        except OSError:
            file.mtime = None
        if path != self.path:
            self.path = path
            self.highlighter.path = path
            self.highlighter.refresh()
        self.widget.document().setModified(False)
        self.toast.emit(f"Saved {name}")
        self.saved.emit(path)
        return True
