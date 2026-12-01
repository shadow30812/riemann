"""
Syntax colouring for source files: which stretches of a text are keywords,
strings, comments and so on, for the reader's text page and its editor.

spans(text, path) returns sorted, non-overlapping (start, length, kind)
triples, with kind one of KINDS; ui/palette.py (syntax_colours) gives each
kind a colour per theme. A span may run over several lines.

The built-in tokenizer knows the common languages (LANGUAGES, picked by
file name, suffix or a #! line). It needs nothing installed, so packaged
builds, which leave Pygments out, colour code too. For other files Pygments
is used when it is installed, its token types folded into the same kinds by
_pygments_kind. The built-in one comes first even when Pygments is there, so
every build colours a file the same way.

The tokenizer is one regular expression per language, no parser. Each
language lists patterns (comments, strings and the like) tried in order
before numbers and names. A name is classed by the word lists, then by
what's around it: after class, struct and the like it is a type, after def,
fn and the like a function; followed by "(" it is a function; in languages
that capitalise type names a capitalised name is a type, and a name in
capitals is a constant. Strings stop at the line end unless the language has
strings that span lines (triple quotes, template strings, raw strings).
"""

import os
import re

KINDS = (
    "keyword",
    "type",
    "builtin",
    "function",
    "string",
    "number",
    "comment",
    "constant",
    "decorator",
    "variable",
    "tag",
    "attribute",
    "preprocessor",
    "inserted",
    "deleted",
)

DQ = r'"(?:[^"\\\n]|\\.)*"'
SQ = r"'(?:[^'\\\n]|\\.)*'"
DQ_MULTI = r'"(?:[^"\\]|\\.)*"'
SQ_MULTI = r"'(?:[^'\\]|\\.)*'"
BACKTICK = r"`(?:[^`\\]|\\.)*`"
CHAR = r"'(?:\\[^'\n]{1,10}|[^'\\\n])'"
SLASH_COMMENT = r"//.*"
BLOCK_COMMENT = r"/\*[\s\S]*?(?:\*/|\Z)"
HASH_COMMENT = r"#.*"
SHELL_COMMENT = r"(?:^|(?<=[\s;|&(]))#.*"
NUMBER = (
    r"\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)"
    r"[a-zA-Z0-9]*\b"
)
IDENT = r"[A-Za-z_]\w*"
_CALL = re.compile(r"[ \t]*\(")


class Language:
    def __init__(
        self,
        name: str,
        patterns: list,
        keywords: str = "",
        types: str = "",
        builtins: str = "",
        constants: str = "",
        selves: str = "",
        ident: str = IDENT,
        ignore_case: bool = False,
        capital_types: bool = False,
        type_intro: str = "",
        func_intro: str = "",
        numbers: bool = True,
    ) -> None:
        self.name = name
        fold = str.lower if ignore_case else str
        self.keywords = frozenset(fold(w) for w in keywords.split())
        self.types = frozenset(fold(w) for w in types.split())
        self.builtins = frozenset(fold(w) for w in builtins.split())
        self.constants = frozenset(fold(w) for w in constants.split())
        self.selves = frozenset(fold(w) for w in selves.split())
        self.type_intro = frozenset(fold(w) for w in type_intro.split())
        self.func_intro = frozenset(fold(w) for w in func_intro.split())
        self.ignore_case = ignore_case
        self.capital_types = capital_types
        self.kinds = {}
        parts = []
        for i, (kind, rx) in enumerate(patterns):
            self.kinds[f"p{i}"] = kind
            parts.append(f"(?P<p{i}>{rx})")
        if numbers:
            parts.append(f"(?P<num>{NUMBER})")
        if ident:
            parts.append(f"(?P<id>{ident})")
        self.regex = re.compile("|".join(parts), re.MULTILINE)

    def spans(self, text: str) -> list:
        out = []
        prev_word, prev_end = "", -1
        for m in self.regex.finditer(text):
            group = m.lastgroup
            start, end = m.span()
            if group == "id":
                word = m.group()
                key = word.lower() if self.ignore_case else word
                kind = self._name_kind(key, word, text, end, prev_word if not text[prev_end:start].strip() else "")
                prev_word, prev_end = key, end
            else:
                kind = "number" if group == "num" else self.kinds[group]
                prev_word = ""
            if kind and end > start:
                out.append((start, end - start, kind))
        return out

    def _name_kind(self, key: str, word: str, text: str, end: int, prev: str) -> str:
        if key in self.keywords:
            return "keyword"
        if key in self.constants:
            return "constant"
        if key in self.selves:
            return "variable"
        if prev in self.type_intro:
            return "type"
        if prev in self.func_intro:
            return "function"
        if key in self.types:
            return "type"
        if key in self.builtins:
            return "builtin"
        if self.capital_types and word[0].isupper() and any(c.islower() for c in word):
            return "type"
        if not self.ignore_case and len(word) > 1 and word.isupper():
            return "constant"
        if _CALL.match(text, end):
            return "function"
        return ""


C_FAMILY_COMMENTS = [("comment", SLASH_COMMENT), ("comment", BLOCK_COMMENT)]

PYTHON = Language(
    "python",
    [
        ("comment", HASH_COMMENT),
        ("string", r"(?:\b[rRbBuUfF]{1,2})?(?:\"\"\"(?:[^\\]|\\.)*?(?:\"\"\"|\Z)|'''(?:[^\\]|\\.)*?(?:'''|\Z))"),
        ("string", r"\b[rRbBuUfF]{1,2}(?:" + DQ + "|" + SQ + ")"),
        ("string", DQ),
        ("string", SQ),
        ("decorator", r"^[ \t]*@[\w.]+"),
    ],
    keywords="and as assert async await break class continue def del elif else except finally for from global "
    "if import in is lambda nonlocal not or pass raise return try while with yield",
    builtins="print len range str int float bool list dict set tuple object type isinstance issubclass super "
    "open enumerate zip map filter sorted reversed min max sum abs any all repr hash id iter next getattr "
    "setattr hasattr delattr callable vars dir input round divmod pow chr ord bytes bytearray frozenset "
    "property staticmethod classmethod format",
    constants="True False None Ellipsis NotImplemented __name__ __file__",
    selves="self cls",
    capital_types=True,
    type_intro="class",
    func_intro="def",
)

JS_KEYWORDS = (
    "break case catch class const continue debugger default delete do else export extends finally for function "
    "if import in instanceof let new return super switch throw try typeof var void while with yield async await "
    "of static get set from as"
)
JS_PATTERNS = [*C_FAMILY_COMMENTS, ("string", DQ), ("string", SQ), ("string", BACKTICK), ("decorator", r"@\w+")]
JS_BUILTINS = (
    "console window document Math JSON Object Array String Number Boolean Promise Map Set Symbol Date RegExp "
    "Error require module exports process globalThis"
)

JAVASCRIPT = Language(
    "javascript",
    JS_PATTERNS,
    keywords=JS_KEYWORDS,
    builtins=JS_BUILTINS,
    constants="true false null undefined NaN Infinity",
    selves="this",
    ident=r"[A-Za-z_$][\w$]*",
    capital_types=True,
    type_intro="class extends implements new",
    func_intro="function",
)

TYPESCRIPT = Language(
    "typescript",
    JS_PATTERNS,
    keywords=JS_KEYWORDS + " interface type enum implements private public protected readonly abstract declare "
    "namespace module keyof infer is satisfies override",
    types="string number boolean any unknown never void object bigint symbol",
    builtins=JS_BUILTINS,
    constants="true false null undefined NaN Infinity",
    selves="this",
    ident=r"[A-Za-z_$][\w$]*",
    capital_types=True,
    type_intro="class interface type enum extends implements new",
    func_intro="function",
)

C_LIKE = Language(
    "c",
    [
        *C_FAMILY_COMMENTS,
        ("preprocessor", r"^[ \t]*#[ \t]*include[ \t]*<[^>\n]*>|^[ \t]*#[ \t]*\w+"),
        ("string", r"(?:\b(?:u8|[uUL]))?" + DQ),
        ("string", CHAR),
        ("keyword", r"@\w+"),
    ],
    keywords="auto break case catch class const constexpr consteval constinit continue default delete do else "
    "enum explicit export extern for friend goto if inline mutable namespace new noexcept operator private "
    "protected public register return sizeof static static_assert static_cast dynamic_cast reinterpret_cast "
    "const_cast struct switch template throw try typedef typeid typename union using virtual volatile while "
    "co_await co_return co_yield concept requires decltype alignas alignof override final layout uniform in out",
    types="void bool char short int long float double signed unsigned size_t ssize_t int8_t int16_t int32_t "
    "int64_t uint8_t uint16_t uint32_t uint64_t intptr_t uintptr_t wchar_t char8_t char16_t char32_t "
    "vec2 vec3 vec4 ivec2 ivec3 ivec4 mat2 mat3 mat4 sampler2D float2 float3 float4",
    constants="true false nullptr NULL TRUE FALSE",
    selves="this",
    type_intro="class struct enum union",
)

JAVA = Language(
    "java",
    [
        *C_FAMILY_COMMENTS,
        ("string", r'"""[\s\S]*?(?:"""|\Z)'),
        ("string", DQ),
        ("string", CHAR),
        ("decorator", r"@\w+"),
    ],
    keywords="abstract assert break case catch class continue default do else enum extends final finally for if "
    "implements import instanceof interface native new package private protected public return static strictfp "
    "super switch synchronized throw throws transient try volatile while var record sealed permits yield def "
    "trait",
    types="boolean byte char double float int long short void",
    constants="true false null",
    selves="this",
    capital_types=True,
    type_intro="class interface enum extends implements new record trait",
)

CSHARP = Language(
    "csharp",
    [
        *C_FAMILY_COMMENTS,
        ("preprocessor", r"^[ \t]*#[ \t]*\w+"),
        ("string", r'\$?@"(?:[^"]|"")*"'),
        ("string", r"\$?" + DQ),
        ("string", CHAR),
    ],
    keywords="abstract as base break case catch checked class const continue default delegate do else enum event "
    "explicit extern finally fixed for foreach goto if implicit in interface internal is lock namespace new "
    "operator out override params private protected public readonly ref return sealed sizeof stackalloc static "
    "struct switch throw try typeof unchecked unsafe using virtual volatile while async await var get set init "
    "record yield where when nameof partial",
    types="bool byte char decimal double float int long object sbyte short string uint ulong ushort void dynamic "
    "nint nuint",
    constants="true false null",
    selves="this",
    capital_types=True,
    type_intro="class interface enum struct record new",
)

GO = Language(
    "go",
    [*C_FAMILY_COMMENTS, ("string", DQ), ("string", BACKTICK), ("string", CHAR)],
    keywords="break case chan const continue default defer else fallthrough for func go goto if import interface "
    "map package range return select struct switch type var",
    types="bool byte complex64 complex128 error float32 float64 int int8 int16 int32 int64 rune string uint uint8 "
    "uint16 uint32 uint64 uintptr any",
    builtins="append cap close complex copy delete imag len make new panic print println real recover min max clear",
    constants="true false nil iota",
    type_intro="type",
    func_intro="func",
)

RUST = Language(
    "rust",
    [
        *C_FAMILY_COMMENTS,
        ("decorator", r"#!?\[[^\]\n]*\]"),
        ("string", r'\b[br]?r(?P<rust_hashes>#+)"[\s\S]*?"(?P=rust_hashes)|\bb?r"[^"]*"'),
        ("string", r"(?:\bb)?" + DQ_MULTI),
        ("string", r"(?:\bb)?" + CHAR),
        ("constant", r"'[A-Za-z_]\w*\b(?!')"),
        ("function", r"\b[A-Za-z_]\w*!(?=\s*[(\[{])"),
    ],
    keywords="as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod "
    "move mut pub ref return static struct super trait type unsafe use where while yield macro_rules",
    types="bool char f32 f64 i8 i16 i32 i64 i128 isize str u8 u16 u32 u64 u128 usize Self",
    constants="true false None Some Ok Err",
    selves="self",
    capital_types=True,
    type_intro="struct enum trait impl type union",
    func_intro="fn",
)

KOTLIN = Language(
    "kotlin",
    [
        *C_FAMILY_COMMENTS,
        ("string", r'"""[\s\S]*?(?:"""|\Z)'),
        ("string", DQ),
        ("string", CHAR),
        ("decorator", r"@\w+"),
    ],
    keywords="as break class continue do else for fun if in interface is object package return super throw try "
    "typealias typeof val var when while by catch constructor finally get import init set where abstract "
    "annotation companion const crossinline data enum expect actual external final infix inline inner internal "
    "lateinit noinline open operator out override private protected public reified sealed suspend tailrec vararg",
    constants="true false null",
    selves="this",
    capital_types=True,
    type_intro="class interface object typealias",
    func_intro="fun",
)

SWIFT = Language(
    "swift",
    [
        *C_FAMILY_COMMENTS,
        ("string", r'"""[\s\S]*?(?:"""|\Z)'),
        ("string", DQ),
        ("decorator", r"@\w+"),
        ("preprocessor", r"#\w+"),
    ],
    keywords="associatedtype class deinit enum extension fileprivate func import init inout internal let open "
    "operator private protocol public rethrows static struct subscript typealias var break case continue default "
    "defer do else fallthrough for guard if in repeat return switch where while as catch is super throw throws "
    "try async await some any mutating nonmutating override convenience required final lazy weak unowned",
    constants="true false nil",
    selves="self Self",
    capital_types=True,
    type_intro="class struct enum protocol extension typealias",
    func_intro="func",
)

DART = Language(
    "dart",
    [
        *C_FAMILY_COMMENTS,
        ("string", r"r?(?:'''[\s\S]*?(?:'''|\Z)|\"\"\"[\s\S]*?(?:\"\"\"|\Z))"),
        ("string", DQ),
        ("string", SQ),
        ("decorator", r"@\w+"),
    ],
    keywords="abstract as assert async await break case catch class const continue covariant default deferred do "
    "dynamic else enum export extends extension external factory final finally for get hide if implements "
    "import in interface is late library mixin new on operator part required rethrow return set show static "
    "super switch sync throw try typedef var void while with yield",
    types="int double num bool String List Map Set",
    constants="true false null",
    selves="this",
    capital_types=True,
    type_intro="class enum mixin extension extends implements with new",
)

PHP = Language(
    "php",
    [
        *C_FAMILY_COMMENTS,
        ("preprocessor", r"<\?(?:php|=)?|\?>"),
        ("comment", HASH_COMMENT),
        ("variable", r"\$\w+"),
        ("string", DQ_MULTI),
        ("string", SQ_MULTI),
    ],
    keywords="abstract and array as break callable case catch class clone const continue declare default do echo "
    "else elseif empty enddeclare endfor endforeach endif endswitch endwhile enum extends final finally fn for "
    "foreach function global goto if implements include include_once instanceof insteadof interface isset list "
    "match namespace new or print private protected public readonly require require_once return static switch "
    "throw trait try unset use var while xor yield",
    constants="true false null",
    ignore_case=True,
    capital_types=True,
    type_intro="class interface trait enum extends implements new",
    func_intro="function",
)

RUBY = Language(
    "ruby",
    [
        ("comment", r"^=begin\b[\s\S]*?(?:^=end\b.*|\Z)"),
        ("comment", HASH_COMMENT),
        ("string", DQ_MULTI),
        ("string", SQ_MULTI),
        ("variable", r"@@?\w+|\$\w+"),
        ("constant", r"(?<![:\w]):[A-Za-z_]\w*[?!]?"),
    ],
    keywords="BEGIN END alias and begin break case class def defined? do else elsif end ensure for if in module next "
    "not or redo rescue retry return super then undef unless until when while yield attr_accessor attr_reader "
    "attr_writer require require_relative include extend private protected public raise lambda proc",
    builtins="puts print p",
    constants="true false nil",
    selves="self",
    ident=r"[A-Za-z_]\w*[?!]?",
    capital_types=True,
    type_intro="class module",
    func_intro="def",
)

SHELL = Language(
    "shell",
    [
        ("variable", r"\$\{[^}\n]*\}|\$\w+|\$[@#?$!*0-9-]"),
        ("comment", SHELL_COMMENT),
        ("string", DQ_MULTI),
        ("string", r"'[^']*'"),
    ],
    keywords="if then else elif fi case esac for select while until do done in function time coproc return exit "
    "break continue local export readonly declare typeset unset shift source alias set trap eval exec",
    builtins="echo printf read cd pwd pushd popd test let getopts mkdir rm cp mv ls cat grep sed awk find chmod "
    "chown sudo",
    constants="true false",
    func_intro="function",
)

POWERSHELL = Language(
    "powershell",
    [
        ("comment", r"<#[\s\S]*?(?:#>|\Z)"),
        ("comment", HASH_COMMENT),
        ("variable", r"\$\{[^}\n]*\}|\$[\w:]+"),
        ("string", DQ_MULTI),
        ("string", r"'(?:[^']|'')*'"),
        ("attribute", r"(?<![\w$])-[A-Za-z]\w*"),
    ],
    keywords="begin break catch class continue data define do dynamicparam else elseif end enum exit filter finally "
    "for foreach from function hidden if in param process return static switch throw trap try until using var while",
    ident=r"[A-Za-z_][\w-]*",
    ignore_case=True,
    func_intro="function",
)

LUA = Language(
    "lua",
    [
        ("comment", r"--\[(?P<lua_c>=*)\[[\s\S]*?(?:\](?P=lua_c)\]|\Z)"),
        ("comment", r"--.*"),
        ("string", r"\[(?P<lua_s>=*)\[[\s\S]*?(?:\](?P=lua_s)\]|\Z)"),
        ("string", DQ),
        ("string", SQ),
    ],
    keywords="and break do else elseif end for function goto if in local not or repeat return then until while",
    builtins="print pairs ipairs type tostring tonumber require table string math os io error pcall setmetatable "
    "getmetatable select next rawget rawset unpack assert",
    constants="true false nil",
    selves="self",
    func_intro="function",
)

SQL = Language(
    "sql",
    [
        ("comment", r"--.*"),
        ("comment", BLOCK_COMMENT),
        ("string", r"'(?:[^']|'')*'"),
        ("variable", r'"[^"\n]*"|`[^`\n]*`'),
    ],
    keywords="select from where and or not insert into values update set delete create table drop alter add column "
    "primary key foreign references index view as join inner left right outer full cross on group by order "
    "having limit offset union all distinct case when then else end is like in between exists default unique "
    "check constraint begin commit rollback transaction with recursive returning if replace trigger function "
    "procedure returns language declare grant revoke asc desc cascade database schema",
    types="int integer bigint smallint tinyint serial bigserial real double precision float decimal numeric varchar "
    "char text boolean bool date time timestamp timestamptz interval json jsonb uuid blob bytea",
    builtins="count sum avg min max coalesce now cast lower upper length substring round",
    constants="null true false",
    ignore_case=True,
)

CSS = Language(
    "css",
    [
        ("comment", BLOCK_COMMENT),
        ("comment", r"(?<![:\w])//.*"),
        ("string", DQ),
        ("string", SQ),
        ("keyword", r"@[\w-]+|!important\b"),
        ("variable", r"--[\w-]+|\$[\w-]+|@[\w-]+"),
        ("number", r"#[0-9a-fA-F]{3,8}\b"),
        ("number", r"-?(?:\d+\.?\d*|\.\d+)(?:%|[a-zA-Z]+)?"),
        ("attribute", r"[A-Za-z-][\w-]*(?=\s*:(?![\w-]*\s*[{,]))"),
        ("type", r"[.#][A-Za-z_-][\w-]*"),
    ],
    ident=r"[A-Za-z_-][\w-]*",
    numbers=False,
)

JSON = Language(
    "json",
    [*C_FAMILY_COMMENTS, ("attribute", DQ + r"(?=\s*:)"), ("string", DQ), ("string", SQ)],
    constants="true false null NaN Infinity",
    ident=r"[A-Za-z_]\w*",
)

YAML = Language(
    "yaml",
    [
        ("comment", SHELL_COMMENT),
        ("preprocessor", r"^(?:---|\.\.\.)(?=\s|$)"),
        ("attribute", r"(?:^|(?<=[\s{,\-]))[\w.\-/]+(?=\s*:(?:\s|$))"),
        ("attribute", r"(?:" + DQ + "|" + SQ + r")(?=\s*:(?:\s|$))"),
        ("string", DQ),
        ("string", r"'(?:[^']|'')*'"),
        ("variable", r"[&*][\w-]+"),
        ("type", r"!!?[\w/]+"),
    ],
    constants="true false null yes no on off True False Null Yes No",
)

TOML = Language(
    "toml",
    [
        ("comment", HASH_COMMENT),
        ("type", r"^[ \t]*\[\[?[^\]\n]+\]\]?"),
        ("attribute", r"^[ \t]*[\w.\-\"']+(?=\s*=)"),
        ("string", r'"""[\s\S]*?(?:"""|\Z)|\'\'\'[\s\S]*?(?:\'\'\'|\Z)'),
        ("string", DQ),
        ("string", r"'[^'\n]*'"),
    ],
    constants="true false inf nan",
)

INI = Language(
    "ini",
    [
        ("comment", r"^[ \t]*[;#].*"),
        ("type", r"^[ \t]*\[[^\]\n]+\]"),
        ("attribute", r"^[ \t]*[^=:\s\[;#][^=:\n]*?(?=[ \t]*[=:])"),
        ("string", DQ),
    ],
    constants="true false yes no on off",
)

MAKEFILE = Language(
    "makefile",
    [
        ("comment", HASH_COMMENT),
        ("keyword", r"^[ \t]*-?(?:ifeq|ifneq|ifdef|ifndef|else|endif|include|define|endef|export|override)\b"),
        ("variable", r"\$\([^)\n]*\)|\$\{[^}\n]*\}|\$[@<^*?%]"),
        ("variable", r"^[ \t]*[\w.]+(?=[ \t]*[:+?!]?=)"),
        ("function", r"^[\w.%/ -]+(?=[ \t]*::?(?!=))"),
        ("string", DQ),
        ("string", SQ),
    ],
    numbers=False,
    ident="",
)

DOCKERFILE = Language(
    "dockerfile",
    [
        ("comment", r"^[ \t]*#.*"),
        (
            "keyword",
            r"^[ \t]*(?i:FROM|RUN|CMD|LABEL|EXPOSE|ENV|ADD|COPY|ENTRYPOINT|VOLUME|USER|WORKDIR|ARG|"
            r"ONBUILD|STOPSIGNAL|HEALTHCHECK|SHELL|MAINTAINER)\b|\b(?i:AS)\b",
        ),
        ("variable", r"\$\{[^}\n]*\}|\$\w+"),
        ("string", DQ),
        ("string", SQ),
    ],
    ident="",
)

DIFF = Language(
    "diff",
    [
        ("keyword", r"^(?:diff|index|\+\+\+|---)\b.*|^(?:\+\+\+|---) .*"),
        ("preprocessor", r"^@@.*"),
        ("inserted", r"^\+.*"),
        ("deleted", r"^-.*"),
    ],
    numbers=False,
    ident="",
)

MARKUP = Language(
    "markup",
    [
        ("comment", r"<!--[\s\S]*?(?:-->|\Z)"),
        ("string", r"<!\[CDATA\[[\s\S]*?(?:\]\]>|\Z)"),
        ("preprocessor", r"<[!?][^>]*>?"),
        ("tag", r"</?[\w:.-]+|/?>"),
        ("attribute", r"(?<=\s)[\w:@.\-]+(?=\s*=)"),
        ("string", r'"[^"]*"|\'[^\']*\''),
        ("constant", r"&#?\w+;"),
    ],
    numbers=False,
    ident="",
)

MARKDOWN = Language(
    "markdown",
    [
        ("string", r"^[ \t]*(?:```|~~~)[\s\S]*?(?:^[ \t]*(?:```|~~~)[ \t]*$|\Z)"),
        ("keyword", r"^#{1,6}[ \t].*"),
        ("comment", r"^[ \t]*>.*"),
        ("string", r"`[^`\n]+`"),
        ("attribute", r"!?\[[^\]\n]*\]\([^)\n]*\)"),
        ("type", r"\*\*[^*\n]+\*\*|__[^_\n]+__"),
        ("constant", r"^[ \t]*(?:[-*+]|\d+[.)])(?=[ \t])"),
    ],
    numbers=False,
    ident="",
)

TEX = Language(
    "tex",
    [
        ("comment", r"(?<!\\)%.*"),
        ("string", r"\$\$[\s\S]*?\$\$|(?<!\\)\$(?:[^$\\\n]|\\.)+\$"),
        ("keyword", r"\\[A-Za-z@]+\*?|\\."),
    ],
    numbers=False,
    ident="",
)

R = Language(
    "r",
    [("comment", HASH_COMMENT), ("string", DQ_MULTI), ("string", SQ_MULTI), ("variable", r"`[^`\n]*`")],
    keywords="if else repeat while function for in next break return",
    builtins="library require c list print cat paste paste0 length data.frame matrix vector apply lapply sapply",
    constants="TRUE FALSE NULL NA NaN Inf T F",
    ident=r"[A-Za-z_.][\w.]*",
)

LANGUAGES = {
    language.name: language
    for language in (
        PYTHON,
        JAVASCRIPT,
        TYPESCRIPT,
        C_LIKE,
        JAVA,
        CSHARP,
        GO,
        RUST,
        KOTLIN,
        SWIFT,
        DART,
        PHP,
        RUBY,
        SHELL,
        POWERSHELL,
        LUA,
        SQL,
        CSS,
        JSON,
        YAML,
        TOML,
        INI,
        MAKEFILE,
        DOCKERFILE,
        DIFF,
        MARKUP,
        MARKDOWN,
        TEX,
        R,
    )
}

SUFFIXES = {
    "python": ".py .pyi .pyw .pyx .pxd .pxi .gyp",
    "javascript": ".js .mjs .cjs .jsx",
    "typescript": ".ts .mts .cts .tsx",
    "c": ".c .h .cc .cpp .cxx .c++ .hh .hpp .hxx .h++ .inl .ipp .tpp .m .mm .cu .cuh .ino .pde .glsl .vert "
    ".frag .hlsl .metal .shader .cginc",
    "java": ".java .scala .sc .groovy .gradle",
    "csharp": ".cs .csx",
    "go": ".go",
    "rust": ".rs",
    "kotlin": ".kt .kts",
    "swift": ".swift",
    "dart": ".dart",
    "php": ".php .phtml",
    "ruby": ".rb .rake .gemspec",
    "shell": ".sh .bash .zsh .ksh .fish .csh .bashrc .zshrc .profile",
    "powershell": ".ps1 .psm1 .psd1",
    "lua": ".lua",
    "sql": ".sql .psql",
    "css": ".css .scss .sass .less .styl",
    "json": ".json .jsonl .ndjson .json5 .geojson .ipynb .avsc",
    "yaml": ".yaml .yml",
    "toml": ".toml",
    "ini": ".ini .cfg .conf .properties .desktop .service .socket .timer .editorconfig .gitconfig .npmrc",
    "makefile": ".mk .mak .make",
    "dockerfile": ".dockerfile",
    "diff": ".diff .patch",
    "markup": ".xml .xsd .xsl .xslt .svg .rss .atom .plist .xaml .csproj .vcxproj .props .targets .ui .qrc "
    ".html .htm .xhtml .vue .svelte",
    "markdown": ".md .markdown .mdown .mkd",
    "tex": ".tex .ltx .sty .cls",
    "r": ".r",
}

NAMES = {
    "makefile": "makefile",
    "gnumakefile": "makefile",
    "dockerfile": "dockerfile",
    "containerfile": "dockerfile",
    "gemfile": "ruby",
    "rakefile": "ruby",
    "vagrantfile": "ruby",
    "podfile": "ruby",
    "brewfile": "ruby",
    "pkgbuild": "shell",
    "justfile": "makefile",
    ".bashrc": "shell",
    ".zshrc": "shell",
    ".profile": "shell",
    ".gitconfig": "ini",
    "jenkinsfile": "java",
}

SHEBANGS = (
    ("python", "python"),
    ("node", "javascript"),
    ("deno", "typescript"),
    ("ruby", "ruby"),
    ("php", "php"),
    ("lua", "lua"),
    ("pwsh", "powershell"),
    ("bash", "shell"),
    ("zsh", "shell"),
    ("sh", "shell"),
    ("fish", "shell"),
    ("ksh", "shell"),
)

_BY_SUFFIX = {suffix: name for name, suffixes in SUFFIXES.items() for suffix in suffixes.split()}


def language_for(path: str, text: str = "") -> Language | None:
    """The built-in language for path (or for its #! line), or None."""
    name = os.path.basename(path or "").lower()
    if name in NAMES:
        return LANGUAGES[NAMES[name]]
    suffix = os.path.splitext(name)[1]
    if suffix in _BY_SUFFIX:
        return LANGUAGES[_BY_SUFFIX[suffix]]
    if name.startswith("dockerfile") or name.startswith("containerfile"):
        return DOCKERFILE
    if text.startswith("#!"):
        first = text[:200].split("\n", 1)[0]
        words = re.split(r"[\s/]+", first[2:])
        for program, language in SHEBANGS:
            if any(word == program or re.fullmatch(re.escape(program) + r"[\d.]*", word) for word in words):
                return LANGUAGES[language]
    return None


def spans(text: str, path: str) -> list:
    """(start, length, kind) for the coloured stretches of text, a file named path; [] when none apply."""
    language = language_for(path, text)
    if language is not None:
        return language.spans(text)
    return _pygments_spans(text, path)


_PYGMENTS_KINDS: dict = {}


def _pygments_kind(ttype) -> str:
    if ttype in _PYGMENTS_KINDS:
        return _PYGMENTS_KINDS[ttype]
    from pygments.token import Comment, Generic, Keyword, Literal, Name, Number, Operator, String

    order = (
        (Comment.Preproc, "preprocessor"),
        (Comment.PreprocFile, "preprocessor"),
        (Comment, "comment"),
        (String, "string"),
        (Number, "number"),
        (Keyword.Type, "type"),
        (Keyword.Constant, "constant"),
        (Keyword, "keyword"),
        (Operator.Word, "keyword"),
        (Name.Builtin.Pseudo, "variable"),
        (Name.Builtin, "builtin"),
        (Name.Function, "function"),
        (Name.Class, "type"),
        (Name.Exception, "type"),
        (Name.Decorator, "decorator"),
        (Name.Tag, "tag"),
        (Name.Attribute, "attribute"),
        (Name.Variable, "variable"),
        (Name.Constant, "constant"),
        (Name.Entity, "constant"),
        (Generic.Inserted, "inserted"),
        (Generic.Deleted, "deleted"),
        (Generic.Heading, "keyword"),
        (Generic.Subheading, "preprocessor"),
        (Literal, "string"),
    )
    kind = next((kind for parent, kind in order if ttype in parent), "")
    _PYGMENTS_KINDS[ttype] = kind
    return kind


def _pygments_spans(text: str, path: str) -> list:
    try:
        from pygments.lexers import get_lexer_for_filename
    except ImportError:
        return []
    try:
        lexer = get_lexer_for_filename(path, code=text[:4096], stripnl=False, ensurenl=False)
    except Exception:
        return []
    out = []
    try:
        for start, ttype, value in lexer.get_tokens_unprocessed(text):
            kind = _pygments_kind(ttype)
            if not kind or not value:
                continue
            if out and out[-1][2] == kind and out[-1][0] + out[-1][1] == start:
                out[-1] = (out[-1][0], out[-1][1] + len(value), kind)
            else:
                out.append((start, len(value), kind))
    except Exception:
        return []
    return out
