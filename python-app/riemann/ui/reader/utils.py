"""
Utility functions for the Reader package.

Handles HTML generation for markdown and text reflow modes.

Both pages typeset maths with KaTeX from a CDN. KATEX_FILES pins each file by
version and by its SHA-384 (subresource integrity, the hash browsers check), so
a changed file on the CDN is refused instead of run; the hashes are the ones
KaTeX publishes for that version. To update, change KATEX_VERSION and every
hash together.
"""

import html
import re
import urllib.parse

import markdown
import markdown.treeprocessors
import markdown.util

from ...core import syntax
from ...core.assets import asset_path
from ...core.endpoints import JSDELIVR_NPM
from ..palette import syntax_colours, tokens

KATEX_VERSION = "0.16.9"
KATEX_CDN = f"{JSDELIVR_NPM}/katex@{KATEX_VERSION}/dist"
KATEX_FILES = {
    "katex.min.css": "sha384-n8MVd4RsNIU0tAv4ct0nTaAbDJwPJzDEaqSD1odI+WdtXRGWt2kTvGFasHpSy3SV",
    "katex.min.js": "sha384-XjKyOOlGwcjNTAIQHIpgOno0Hl1YQqzUOEleOLALmuqehneUG+vnGctmUb0ZY0l8",
    "contrib/auto-render.min.js": "sha384-+VBxd3r6XgURycqtZ117nYw44OOcIax56Z4dCRWbxyPt0Koah1uHoK0o4+/RRE05",
}


def _katex_tag(name: str) -> str:
    url, sri = f"{KATEX_CDN}/{name}", KATEX_FILES[name]
    if name.endswith(".css"):
        return f'<link rel="stylesheet" href="{url}" integrity="{sri}" crossorigin="anonymous">'
    return f'<script defer src="{url}" integrity="{sri}" crossorigin="anonymous"></script>'


KATEX_HEAD = "\n".join(_katex_tag(name) for name in KATEX_FILES) + """
<script>
    document.addEventListener("DOMContentLoaded", function() {
        renderMathInElement(document.body, {
            delimiters: [
                {left: '$$', right: '$$', display: true},
                {left: '$', right: '$', display: false}
            ],
            throwOnError: false
        });
    });
</script>
"""


def generate_reflow_html(text: str, dark_mode: bool) -> str:
    """An HTML page for reflowed text, with KaTeX for the maths."""
    escaped_text = html.escape(text)
    t = tokens(dark_mode)
    bg = t["canvas"] if dark_mode else t["surface"]
    fg = t["text"]

    katex_cdn = KATEX_HEAD

    style = f"""
    body {{
        background: {bg};
        color: {fg};
        padding: 32px 48px;
        font-family: sans-serif;
        white-space: pre-wrap;
        line-height: 1.6;
        margin: 0;
    }}
    """

    return f"<!DOCTYPE html><html><head>{katex_cdn}<style>{style}</style></head><body>{escaped_text}</body></html>"


SAFE_SCHEMES = ("http", "https", "mailto")
_URL_SCHEME = re.compile(r"([a-z][a-z0-9+.\-]*):", re.I)
_URL_IGNORED = re.compile(r"[\x00-\x20\x7f]+")
BLOCKED_URL = "#blocked"


def url_is_safe(url: str, schemes: tuple = ()) -> bool:
    """
    True for relative URLs and for http, https, mailto and the given extra
    schemes, judged as a browser reads the attribute: entities decoded, and
    the whitespace and control characters it skips removed.
    """
    text = html.unescape(url.replace(markdown.util.AMP_SUBSTITUTE, "&"))
    match = _URL_SCHEME.match(_URL_IGNORED.sub("", text))
    return match is None or match.group(1).lower() in SAFE_SCHEMES + tuple(schemes)


class _SafeLinks(markdown.treeprocessors.Treeprocessor):
    def __init__(self, md, schemes: tuple) -> None:
        super().__init__(md)
        self.schemes = schemes

    def run(self, root) -> None:
        for element in root.iter():
            for attr in ("href", "src"):
                value = element.get(attr)
                if value is not None and not url_is_safe(value, self.schemes):
                    element.set(attr, BLOCKED_URL)


def render_markdown_safely(
    markdown_text: str, extensions: tuple = ("fenced_code", "tables"), schemes: tuple = ()
) -> str:
    """
    Markdown to HTML with raw HTML shown as text and every link and image
    limited to url_is_safe.

    A Markdown file may come from anywhere. Python-Markdown copies raw HTML
    (including <script>) straight through and keeps javascript: links, and the
    reader's preview runs with JavaScript on. The links are checked on the
    parsed tree, after the inline patterns ran, rather than on the source, so
    javascript&#58; and other encodings are caught as the browser decodes them.
    """
    md = markdown.Markdown(extensions=list(extensions))
    md.preprocessors.deregister("html_block")
    md.inlinePatterns.deregister("html")
    md.treeprocessors.register(_SafeLinks(md, tuple(schemes)), "riemann_safe_links", 1)
    return md.convert(markdown_text)


def emoji_font_style() -> str:
    """A style block that falls back to the bundled colour emoji font for characters the page font lacks."""
    font_path = asset_path("fonts", "NotoColorEmoji.ttf")
    font_uri = "file:///" + urllib.parse.quote(font_path.replace("\\", "/"))
    return f"""<style>
    @font-face {{ font-family: "Riemann Noto Emoji"; src: url("{font_uri}") format("truetype"); }}
    body, p, span, div, h1, h2, h3, h4, h5, h6, table, th, td, li, pre, code {{
        font-family: inherit, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Riemann Noto Emoji",
            "Twemoji Mozilla" !important;
    }}
</style>"""


def _document_page(body: str, dark_mode: bool, head: str = "", extra_css: str = "") -> str:
    t = tokens(dark_mode)
    bg = t["canvas"] if dark_mode else t["surface"]
    style = f"""
    body {{ background:{bg}; color:{t["text"]}; padding:32px 48px; font-family: sans-serif;
        margin: 0; line-height: 1.6; }}
    pre {{ background: {t["raised"]}; padding: 10px; border-radius: 5px; overflow-x: auto; }}
    code {{ font-family: monospace; }}
    a {{ color: {t["accent"]}; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ border: 1px solid {t["border_strong"]}; padding: 8px; text-align: left; }}
    .riemann-note {{ color: {t["muted"]}; font-style: italic; }}
    {extra_css}
    """
    return (
        f'<!DOCTYPE html><html><head><meta charset="utf-8">{head}<style>{style}</style>{emoji_font_style()}</head>'
        f"<body>{body}</body></html>"
    )


def generate_markdown_html(markdown_text: str, dark_mode: bool, note: str = "") -> str:
    """Markdown rendered as an HTML page, with KaTeX for the maths; note is shown under it."""
    body = render_markdown_safely(markdown_text)
    if note:
        body += f'<p class="riemann-note">{html.escape(note)}</p>'
    return _document_page(body, dark_mode, head=KATEX_HEAD)


HIGHLIGHT_LIMIT = 1024 * 1024


def highlighted_code(text: str, path: str) -> str:
    """
    text as a <pre> block, its stretches classed by core/syntax.py kind
    (sx-keyword, sx-string...) when the text is under HIGHLIGHT_LIMIT
    characters (colouring runs on the UI thread), plain otherwise; syntax_css
    gives the classes their colours.
    """
    parts = []
    pos = 0
    if len(text) <= HIGHLIGHT_LIMIT:
        for start, length, kind in syntax.spans(text, path):
            parts.append(html.escape(text[pos:start]))
            parts.append(f'<span class="sx-{kind}">{html.escape(text[start:start + length])}</span>')
            pos = start + length
    parts.append(html.escape(text[pos:]))
    return f'<pre class="code">{"".join(parts)}</pre>'


def syntax_css(dark_mode: bool) -> str:
    """Colours for the classes highlighted_code puts on code, in the page theme."""
    colours = syntax_colours(tokens(dark_mode))
    rules = [f".sx-{kind} {{ color: {colour}; }}" for kind, colour in colours.items()]
    rules.append(".sx-comment { font-style: italic; }")
    return "\n".join(rules)


def generate_document_html(body: str, dark_mode: bool, note: str = "") -> str:
    """
    A document already turned into clean HTML (an e-book, through
    core/html_clean.py) as a page in the same frame as Markdown; note is shown
    above it. No KaTeX: the body has no TeX to typeset.
    """
    if note:
        body = f'<p class="riemann-note">{html.escape(note)}</p>' + body
    return _document_page(
        body,
        dark_mode,
        extra_css="img { max-width: 100%; height: auto; } section + section { margin-top: 3em; }",
    )


def generate_text_html(text: str, path: str, dark_mode: bool, note: str = "") -> str:
    """A plain text or source file as an HTML page in the same frame as Markdown; note is shown under it."""
    body = highlighted_code(text, path)
    if note:
        body += f'<p class="riemann-note">{html.escape(note)}</p>'
    return _document_page(
        body, dark_mode, extra_css="pre { font-size: 13px; line-height: 1.45; }\n" + syntax_css(dark_mode)
    )
