"""Tree-sitter structure extraction.

Parses source text into a syntax tree WITHOUT running it, then walks the tree to find:
- functions (name, params, length, cyclomatic complexity, deepest loop nesting)
- loops, and which calls happen inside loops (DB/HTTP/IO calls in loops = N+1 candidates)
- imports

Grammars come from the per-language wheels (tree-sitter-python, -javascript, -typescript),
which ship compiled grammars, so nothing is downloaded or compiled at runtime.
"""

import logging
from collections.abc import Iterator
from functools import cache

import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from app.scanners.models import CallSite, FileStructure, FunctionInfo, LoopInfo

logger = logging.getLogger(__name__)

_LANGS = {
    "python": tree_sitter_python.language,
    "javascript": tree_sitter_javascript.language,
    "typescript": tree_sitter_typescript.language_typescript,
    "tsx": tree_sitter_typescript.language_tsx,
}

FUNCTION_NODES = {
    "python": {"function_definition"},
    "js": {"function_declaration", "method_definition", "arrow_function", "function_expression",
           "generator_function_declaration"},
}  # fmt: skip
LOOP_NODES = {
    "python": {"for_statement", "while_statement", "for_in_clause"},
    "js": {"for_statement", "for_in_statement", "while_statement", "do_statement"},
}
BRANCH_NODES = {
    "python": {"if_statement", "elif_clause", "for_statement", "while_statement", "except_clause",
               "conditional_expression", "case_clause", "for_in_clause", "if_clause",
               "boolean_operator"},
    "js": {"if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement",
           "catch_clause", "ternary_expression", "switch_case"},
}  # fmt: skip
CALL_NODES = {"python": {"call"}, "js": {"call_expression"}}
IMPORT_NODES = {"python": {"import_statement", "import_from_statement"}, "js": {"import_statement"}}
# Array iteration callbacks behave like loops for N+1 purposes.
JS_ITERATORS = {"forEach", "map", "filter", "reduce", "some", "every", "flatMap"}

DB_METHODS = {
    "execute", "executemany", "executescript", "fetchone", "fetchall", "fetchmany", "query",
    "raw", "filter", "filter_by", "find", "find_one", "findOne", "findMany", "findUnique",
    "findFirst", "findAll", "findById", "aggregate", "insert_one", "update_one", "delete_one",
    "save", "bulk_create", "scalar", "scalars", "count",
}  # fmt: skip
DB_RECEIVERS = {"cursor", "cur", "conn", "connection", "db", "session", "objects", "prisma",
                "knex", "pool", "client", "collection", "model", "repo", "repository"}  # fmt: skip
HTTP_PREFIXES = ("requests.", "httpx.", "axios.", "urllib.request.", "aiohttp.", "http.")
HTTP_NAMES = {"fetch", "urlopen"}
IO_NAMES = {"open", "readFile", "writeFile", "readFileSync", "writeFileSync", "read_text",
            "write_text"}  # fmt: skip


@cache
def _parser(language: str) -> Parser:
    return Parser(Language(_LANGS[language]()))


def supported(language: str | None) -> bool:
    return language in _LANGS


def _family(language: str) -> str:
    return "python" if language == "python" else "js"


def classify_call(name: str) -> str:
    last = name.rsplit(".", 1)[-1]
    parts = {p.lower() for p in name.split(".")[:-1]}
    if name.startswith(HTTP_PREFIXES) or last in HTTP_NAMES:
        return "http"
    if last in IO_NAMES:
        return "io"
    if last in DB_METHODS and (parts & DB_RECEIVERS or any("session" in p for p in parts)):
        return "db"
    if last in {"execute", "executemany", "raw", "query"}:
        return "db"
    return "other"


def _walk(node: Node) -> Iterator[Node]:
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None and node.text else ""


def _call_name(node: Node, family: str) -> str:
    fn = node.child_by_field_name("function")
    return _text(fn).replace("\n", "").replace(" ", "")[:120] if fn is not None else ""


_NAMED_PARENTS = ("variable_declarator", "pair", "assignment_expression")


def _function_name(node: Node) -> str:
    name = node.child_by_field_name("name")
    if name is not None:
        return _text(name)
    parent = node.parent  # const handler = (req) => {...}
    if parent is not None and parent.type in (
        "variable_declarator",
        "pair",
        "assignment_expression",
    ):
        target = (
            parent.child_by_field_name("name")
            or parent.child_by_field_name("key")
            or (parent.child_by_field_name("left"))
        )
        return _text(target) or "<anonymous>"
    return "<anonymous>"


def _params(node: Node) -> list[str]:
    params = node.child_by_field_name("parameters") or node.child_by_field_name("parameter")
    if params is None:
        return []
    out = []
    for child in params.named_children:
        if child.type in (
            "identifier",
            "typed_parameter",
            "default_parameter",
            "typed_default_parameter",
            "required_parameter",
            "optional_parameter",
            "assignment_pattern",
            "list_splat_pattern",
            "dictionary_splat_pattern",
        ):
            ident = child.child_by_field_name("name") or child.child_by_field_name("pattern") or (
                child.child_by_field_name("left")
            )  # fmt: skip
            out.append(_text(ident or child).split(":")[0].strip())
    return out


def _is_loop(node: Node, family: str) -> bool:
    if node.type in LOOP_NODES[family]:
        return True
    if family == "js" and node.type in ("arrow_function", "function_expression"):
        parent = node.parent.parent if node.parent is not None else None  # args -> call
        if parent is not None and parent.type == "call_expression":
            return _call_name(parent, family).rsplit(".", 1)[-1] in JS_ITERATORS
    return False


def _loop_depth(node: Node, family: str, stop: Node) -> int:
    depth = 0
    cur = node.parent
    while cur is not None and cur != stop:
        if _is_loop(cur, family):
            depth += 1
        cur = cur.parent
    return depth


def analyse_source(
    path: str, language: str, source: str, changed_lines: set[int] | None = None
) -> FileStructure:
    structure = FileStructure(path=path, language=language)
    if not supported(language):
        return structure
    family = _family(language)
    tree = _parser(language).parse(source.encode("utf-8"))
    root = tree.root_node
    structure.parse_error = root.has_error
    changed_lines = changed_lines or set()
    lines = source.splitlines()

    for node in _walk(root):
        if node.type in IMPORT_NODES[family]:
            structure.imports.append(_text(node)[:200])
        elif _is_loop(node, family) and node.type not in ("arrow_function", "function_expression"):
            structure.loops.append(
                LoopInfo(
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
                    depth=_loop_depth(node, family, root) + 1,
                )
            )
        if node.type in FUNCTION_NODES[family]:
            structure.functions.append(_function_info(node, family, changed_lines, lines))
    return structure


def _function_info(node: Node, family: str, changed: set[int], lines: list[str]) -> FunctionInfo:
    start, end = node.start_point[0] + 1, node.end_point[0] + 1
    complexity, max_depth, calls = 1, 0, []
    for child in _walk(node):
        if child is not node and child.type in FUNCTION_NODES[family]:
            continue  # nested functions are reported separately (their nodes still walked)
        if child.type in BRANCH_NODES[family]:
            complexity += 1
        elif family == "js" and child.type == "binary_expression":
            op = child.child_by_field_name("operator")
            complexity += 1 if _text(op) in ("&&", "||", "??") else 0
        if _is_loop(child, family):
            max_depth = max(max_depth, _loop_depth(child, family, node) + 1)
        if child.type in CALL_NODES[family]:
            depth = _loop_depth(child, family, node)
            name = _call_name(child, family)
            if depth > 0 and name:
                calls.append(
                    CallSite(name=name, line=child.start_point[0] + 1, kind=classify_call(name))
                )
    return FunctionInfo(
        name=_function_name(node),
        start_line=start,
        end_line=end,
        params=_params(node),
        length=end - start + 1,
        complexity=complexity,
        max_loop_depth=max_depth,
        calls_in_loops=calls,
        changed=any(start <= ln <= end for ln in changed),
        source="\n".join(lines[start - 1 : end])[:6000],
    )
