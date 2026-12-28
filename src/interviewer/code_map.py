"""Code map (INGEST-2): the files of a program with their key symbols, each with its line.

Python and TypeScript (with JavaScript) are read by a parser of the language, which also copes
with a file that has errors in it. For other languages, a line that starts like a definition counts.
"""

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath

import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

LANGUAGES = {
    suffix: language
    for language, suffixes in {
        "Python": ".py .pyi",
        "TypeScript": ".ts .mts .cts .tsx",
        "JavaScript": ".js .mjs .cjs .jsx",
        "Batch": ".bat .cmd",
        "C": ".c .h",
        "C#": ".cs",
        "C++": ".cc .cpp .cxx .hh .hpp .hxx",
        "Dart": ".dart",
        "Elixir": ".ex .exs",
        "Go": ".go",
        "Java": ".java",
        "Julia": ".jl",
        "Kotlin": ".kt .kts",
        "Lua": ".lua",
        "PHP": ".php",
        "PowerShell": ".ps1 .psm1",
        "R": ".r",
        "Ruby": ".rb",
        "Rust": ".rs",
        "SQL": ".sql",
        "Scala": ".scala",
        "Shell": ".bash .sh .zsh",
        "Svelte": ".svelte",
        "Swift": ".swift",
        "Vue": ".vue",
    }.items()
    for suffix in suffixes.split()
}
SIGNATURE_LENGTH = 160

_PYTHON = Language(tree_sitter_python.language())
_TYPESCRIPT = Language(tree_sitter_typescript.language_typescript())
_TSX = Language(tree_sitter_typescript.language_tsx())  # reads JavaScript too
_GRAMMARS = {suffix: _PYTHON for suffix in (".py", ".pyi")}
_GRAMMARS |= {suffix: _TYPESCRIPT for suffix in (".ts", ".mts", ".cts")}
_GRAMMARS |= {suffix: _TSX for suffix in (".tsx", ".js", ".mjs", ".cjs", ".jsx")}

# The kinds of syntax node, of all the grammars together: what is a symbol, ...
_FUNCTIONS = {"arrow_function", "function_expression", "generator_function", "class"}
_SYMBOLS = _FUNCTIONS | {
    "abstract_class_declaration",
    "abstract_method_signature",
    "class_declaration",
    "class_definition",
    "enum_declaration",
    "function_declaration",
    "function_definition",
    "function_signature",
    "generator_function_declaration",
    "interface_declaration",
    "internal_module",
    "method_definition",
    "method_signature",
    "module",
    "type_alias_declaration",
    "type_alias_statement",
}
# ... which of those have members that are symbols too, ...
_CONTAINERS = {
    "abstract_class_declaration",
    "class",
    "class_declaration",
    "class_definition",
    "interface_declaration",
    "internal_module",
    "module",
}
# ... which give a name to a value, in the field named here, that can be a function, a class or an
# object with functions in it, ...
_NAMED_VALUES = {
    "assignment_expression": "right",
    "pair": "value",
    "public_field_definition": "value",
    "variable_declarator": "value",
}
_VALUE_WRAPPERS = {"as_expression", "parenthesized_expression", "satisfies_expression"}
# ... and what can stand around a symbol without being one, such as an "if" or an "export".
_WRAPPERS = _VALUE_WRAPPERS | {
    "ERROR",
    "ambient_declaration",
    "block",
    "class_body",
    "decorated_definition",
    "elif_clause",
    "else_clause",
    "except_clause",
    "export_statement",
    "expression_statement",
    "finally_clause",
    "if_statement",
    "lexical_declaration",
    "object",
    "statement_block",
    "try_statement",
    "variable_declaration",
    "with_statement",
}

_DEFINITION = re.compile(
    r"""\s*
    (?:(?:pub(?:\([^)]*\))?|public|private|protected|internal|static|final|abstract|sealed|open
        |partial|override|virtual|async|export|default|data|case|inline|unsafe|const|local
        |typedef)\s+)*
    (?:class|interface|struct|enum|trait|record|protocol|namespace|module|defmodule|object
        |type|impl|func|fun|fn|function|def|defp)\s+
    (?:\([^)]*\)\s*)?                                   # the receiver of a method in Go
    [A-Za-z_][\w.:$-]*[?!]?
    \s*(?:$|[(<{\[:;=]|(?:extends|implements|for|struct|interface|do)\b)""",
    re.VERBOSE,
)


@dataclass(frozen=True)
class Symbol:
    line: int
    depth: int  # 1 for a member of a class, and so on
    signature: str


@dataclass(frozen=True)
class Module:
    path: str
    lines: int
    symbols: list[Symbol]
    has_errors: bool  # the parser had to guess, so symbols may be missing

    @property
    def language(self) -> str:
        return LANGUAGES[PurePosixPath(self.path).suffix.lower()]


def read_module(path: str, text: bytes, lines: int) -> Module:
    """Find the symbols of a file of code, given in its working form."""
    grammar = _GRAMMARS.get(PurePosixPath(path).suffix.lower())
    if grammar is None:
        return Module(path, lines, list(_defining_lines(text.decode())), False)
    root = Parser(grammar).parse(text).root_node
    return Module(path, lines, list(_symbols(root)), root.has_error)


def _symbols(root: Node) -> Iterator[Symbol]:
    # A list of what is left to visit, because recursion could go too deep in generated code.
    left = [(node, 0) for node in reversed(root.named_children)]
    while left:
        node, depth = left.pop()
        inside: list[Node] = []
        if node.type in _WRAPPERS:
            inside = node.named_children
        elif node.type in _NAMED_VALUES:
            whole = node.child_by_field_name(_NAMED_VALUES[node.type])
            value = _unwrapped(whole)
            exported = node.type == "variable_declarator" and node.parent and node.parent.parent
            if value and value.type in _FUNCTIONS:
                body = value.child_by_field_name("body")
                yield _symbol(node, depth, body)
                if body and value.type in _CONTAINERS:
                    inside = body.named_children
                    depth += 1
            elif value and _has_functions(value):
                yield _symbol(node, depth, whole)
                inside = value.named_children
                depth += 1
            elif exported and exported.type == "export_statement":
                yield _symbol(node, depth, whole)
        elif node.type in _SYMBOLS:
            body = node.child_by_field_name("body") or node.child_by_field_name("value")
            yield _symbol(node, depth, body)
            if body and node.type in _CONTAINERS:
                inside = body.named_children
                depth += 1
        left += [(child, depth) for child in reversed(inside)]


def _unwrapped(value: Node | None) -> Node | None:
    """The value itself, without the parentheses or the type around it."""
    while value and value.type in _VALUE_WRAPPERS:
        value = value.named_children[0] if value.named_children else None
    return value


def _has_functions(value: Node) -> bool:
    """Whether it is an object with functions in it, and so more than data."""
    left = [value] if value.type == "object" else []
    while left:
        for member in left.pop().named_children:
            inner = _unwrapped(member.child_by_field_name("value"))
            if member.type == "method_definition" or (inner and inner.type in _FUNCTIONS):
                return True
            if inner and inner.type == "object":
                left.append(inner)
    return False


def _symbol(node: Node, depth: int, body: Node | None) -> Symbol:
    text = node.text or b""
    if body:
        text = text[: body.start_byte - node.start_byte]
    return Symbol(node.start_point.row + 1, depth, _signature(text.decode("utf-8", "replace")))


def _defining_lines(text: str) -> Iterator[Symbol]:
    for number, line in enumerate(text.split("\n"), 1):
        line = line[: SIGNATURE_LENGTH * 2]  # a line of generated code can be very long
        if _DEFINITION.match(line):
            yield Symbol(number, 0, _signature(line))


def _signature(text: str) -> str:
    text = re.sub(r"([(\[])\s*\n\s*", r"\1", text)  # one that is spread over lines
    text = re.sub(r",?\s*\n\s*([)\]])", r"\1", text)
    text = re.sub(r"\s*(=>|[={:;])$", "", " ".join(text.split()))
    return text if len(text) <= SIGNATURE_LENGTH else text[: SIGNATURE_LENGTH - 3] + "..."


def _literal(path: str) -> str:
    """The path as Markdown code, so that a name like __init__.py is shown as it is."""
    shown = "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in path)
    ticks = "`" * (max(map(len, re.findall("`+", shown)), default=0) + 1)
    space = " " if "`" in (shown[0], shown[-1]) else ""
    return f"{ticks}{space}{shown}{space}{ticks}"


def code_map(modules: list[Module]) -> str:
    """The map as Markdown. The symbols are in code blocks, where nothing in them is markup."""
    languages = Counter(module.language for module in modules)
    parts = [
        "# Code map\n\nThe number before each symbol is its line in the file.\n",
        "".join(f"- {language}: {count}\n" for language, count in languages.most_common()),
    ]
    for module in modules:
        errors = ", not fully understood: symbols may be missing" if module.has_errors else ""
        parts.append(
            f"## {_literal(module.path)}\n\n{module.language}, lines: {module.lines}{errors}\n"
        )
        if module.symbols:
            rows = [f"{s.line:6}  {'  ' * s.depth}{s.signature}\n" for s in module.symbols]
            parts.append(f"```\n{''.join(rows)}```\n")
    return "\n".join(parts)
