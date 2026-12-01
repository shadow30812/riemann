"""
Syntax colouring of source files (core/syntax.py): the built-in tokenizer,
the classed HTML of the reader's text page and preview, the editor's
highlighter and the code colours of each theme.
"""

import builtins
import sys

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QWidget

from riemann.core import syntax
from riemann.ui import palette
from riemann.ui.palette import CONTRAST, DARK, LIGHT, SYNTAX_CONTRAST, SYNTAX_DARK, SYNTAX_LIGHT
from riemann.ui.reader.mixins.text_edit import TextEditor
from riemann.ui.reader.utils import generate_text_html, highlighted_code


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


@pytest.fixture
def no_pygments(monkeypatch):
    real_import = builtins.__import__

    def refuse(name, *args, **kwargs):
        if name == "pygments" or name.startswith("pygments."):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)


def coloured(text, path):
    return [(kind, text[start : start + length]) for start, length, kind in syntax.spans(text, path)]


def test_python_is_coloured_without_pygments(no_pygments):
    text = '@dataclass\nclass Foo(Base):\n    """Doc\n    string"""\n    def bar(self, n=0x1F):\n        # note\n'
    text += '        return print(f"hi {n}", None, MAX_N)\n'
    found = coloured(text, "a.py")
    assert ("decorator", "@dataclass") in found
    assert ("keyword", "class") in found
    assert ("type", "Foo") in found
    assert ("string", '"""Doc\n    string"""') in found
    assert ("function", "bar") in found
    assert ("variable", "self") in found
    assert ("number", "0x1F") in found
    assert ("comment", "# note") in found
    assert ("builtin", "print") in found
    assert ("string", 'f"hi {n}"') in found
    assert ("constant", "None") in found
    assert ("constant", "MAX_N") in found


@pytest.mark.parametrize(
    "path, text, expected",
    [
        (
            "main.c",
            '#include <stdio.h>\nint main(void) { printf("%d", NULL); }',
            [
                ("preprocessor", "#include <stdio.h>"),
                ("type", "int"),
                ("function", "main"),
                ("string", '"%d"'),
                ("constant", "NULL"),
            ],
        ),
        (
            "app.js",
            "const x = `t`; function f(a) { return this.a; } /* c */",
            [
                ("keyword", "const"),
                ("string", "`t`"),
                ("function", "f"),
                ("variable", "this"),
                ("comment", "/* c */"),
            ],
        ),
        (
            "lib.rs",
            "fn main<'a>() { println!(\"hi\"); let c = 'x'; }",
            [
                ("keyword", "fn"),
                ("function", "main"),
                ("constant", "'a"),
                ("function", "println!"),
                ("string", '"hi"'),
                ("string", "'x'"),
            ],
        ),
        (
            "Main.java",
            "@Override public String name() { return null; }",
            [
                ("decorator", "@Override"),
                ("keyword", "public"),
                ("type", "String"),
                ("function", "name"),
                ("constant", "null"),
            ],
        ),
        (
            "q.sql",
            "SELECT COUNT(*) FROM t WHERE x = 'a' -- c",
            [
                ("keyword", "SELECT"),
                ("builtin", "COUNT"),
                ("string", "'a'"),
                ("comment", "-- c"),
            ],
        ),
        ("run", '#!/usr/bin/env bash\necho "$HOME" # hi\n', [("builtin", "echo"), ("comment", "# hi")]),
        (
            "Makefile",
            "CC := gcc\nall: main.o\n\t$(CC) -o $@\n",
            [
                ("variable", "CC"),
                ("function", "all"),
                ("variable", "$(CC)"),
                ("variable", "$@"),
            ],
        ),
        (
            "a.json",
            '{"a": [1, true, "s"]}',
            [
                ("attribute", '"a"'),
                ("number", "1"),
                ("constant", "true"),
                ("string", '"s"'),
            ],
        ),
        (
            "a.xml",
            '<a href="x">t &amp; <!-- c --></a>',
            [
                ("tag", "<a"),
                ("attribute", "href"),
                ("string", '"x"'),
                ("constant", "&amp;"),
                ("comment", "<!-- c -->"),
            ],
        ),
        (
            "x.diff",
            "@@ -1 +1 @@\n-old\n+new\n",
            [("preprocessor", "@@ -1 +1 @@"), ("deleted", "-old"), ("inserted", "+new")],
        ),
    ],
)
def test_common_languages_are_coloured(no_pygments, path, text, expected):
    found = coloured(text, path)
    for item in expected:
        assert item in found, (item, found)


def test_spans_are_sorted_and_do_not_overlap():
    text = 'x = "a # b"  # c\ny = 1\n' * 50
    spans = syntax.spans(text, "a.py")
    ends = 0
    for start, length, kind in spans:
        assert start >= ends and length > 0 and kind in syntax.KINDS
        ends = start + length


def test_plain_text_and_unknown_files_have_no_colours(no_pygments):
    assert syntax.spans("if x: print(1)", "notes.txt") == []
    assert syntax.spans("if x: print(1)", "data.unknownext") == []


def test_pygments_colours_languages_the_tokenizer_lacks():
    pytest.importorskip("pygments")
    found = coloured('main = putStrLn "hi" -- c\n', "a.hs")
    assert ("string", '"hi"') in found
    assert ("comment", "-- c") in found


def test_text_page_classes_code_and_colours_the_classes_for_the_theme(no_pygments):
    page = generate_text_html("def f():\n    return '<b>'\n", "a.py", dark_mode=True)
    assert '<span class="sx-keyword">def</span>' in page
    assert '<span class="sx-string">&#x27;&lt;b&gt;&#x27;</span>' in page
    assert f".sx-keyword {{ color: {SYNTAX_DARK['keyword']}; }}" in page
    light = generate_text_html("def f(): pass\n", "a.py", dark_mode=False)
    assert f".sx-keyword {{ color: {SYNTAX_LIGHT['keyword']}; }}" in light


def test_text_over_the_limit_is_shown_plain(monkeypatch):
    monkeypatch.setattr("riemann.ui.reader.utils.HIGHLIGHT_LIMIT", 10)
    assert (
        highlighted_code("def f(): pass  # long enough", "a.py")
        == '<pre class="code">def f(): pass  # long enough</pre>'
    )


def test_preview_tab_colours_code(qapp, tmp_path, no_pygments):
    from riemann.ui.browser.preview import PreviewTextTab

    path = tmp_path / "a.py"
    path.write_text("def f():\n    return 1\n", encoding="utf-8")
    tab = PreviewTextTab(str(path), dark_mode=True)
    try:
        page = tab._code_html(path.read_text(encoding="utf-8"), str(path))
        assert '<span class="sx-keyword">def</span>' in page
        assert SYNTAX_DARK["keyword"] in page
    finally:
        tab.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _colour_at(editor, block_number, column):
    block = editor.widget.document().findBlockByNumber(block_number)
    for fmt in block.layout().formats():
        if fmt.start <= column < fmt.start + fmt.length:
            return fmt.format.foreground().color().name().upper()
    return None


@pytest.fixture
def editor(qapp):
    parent = QWidget()
    editor = TextEditor(parent)
    editor.apply_theme(DARK)
    yield editor
    editor.close()
    parent.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_editor_colours_code_when_it_opens(editor, tmp_path):
    path = tmp_path / "a.py"
    path.write_text('def f():\n    """multi\n    line"""\n    return 1\n', encoding="utf-8")
    assert editor.open(str(path)) == ""
    assert _colour_at(editor, 0, 0) == SYNTAX_DARK["keyword"]
    assert _colour_at(editor, 2, 4) == SYNTAX_DARK["string"]
    assert _colour_at(editor, 3, 11) == SYNTAX_DARK["number"]
    assert not editor.widget.document().isModified()


def test_the_editor_recolours_after_typing_and_follows_the_theme(editor, tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\ny = 2\n", encoding="utf-8")
    editor.open(str(path))
    assert _colour_at(editor, 1, 0) is None
    cursor = QTextCursor(editor.widget.document())
    cursor.insertText('"""\n')
    assert editor.highlighter._timer.isActive()
    editor.highlighter._timer.timeout.emit()
    assert _colour_at(editor, 2, 0) == SYNTAX_DARK["string"]
    assert not editor.highlighter._timer.isActive()
    editor.apply_theme(LIGHT)
    assert _colour_at(editor, 2, 0) == SYNTAX_LIGHT["string"]
    assert not editor.highlighter._timer.isActive()


def test_the_editor_leaves_plain_text_plain(editor, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("def is not a keyword here\n", encoding="utf-8")
    editor.open(str(path))
    assert _colour_at(editor, 0, 0) is None


def _ratio(a, b):
    def luminance(value):
        value = value.lstrip("#")
        channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    x, y = luminance(a), luminance(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


@pytest.mark.parametrize(
    "colours, theme, needed",
    [(SYNTAX_DARK, DARK, 4.5), (SYNTAX_LIGHT, LIGHT, 4.5), (SYNTAX_CONTRAST, CONTRAST, 7)],
)
def test_code_colours_are_readable_and_cover_every_kind(colours, theme, needed):
    assert set(colours) == set(syntax.KINDS)
    for kind, colour in colours.items():
        for background in ("canvas", "surface", "raised"):
            assert _ratio(colour, theme[background]) >= needed, (kind, background)


def test_syntax_colours_follow_the_theme_tables():
    assert palette.syntax_colours(DARK) is SYNTAX_DARK
    assert palette.syntax_colours(LIGHT) is SYNTAX_LIGHT
    assert palette.syntax_colours(CONTRAST) is SYNTAX_CONTRAST
