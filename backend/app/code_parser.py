import tree_sitter_javascript as tsjs
import tree_sitter_python as tspython
import tree_sitter_typescript as tsts
from tree_sitter import Language, Parser

LANG_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
}
CLASS_PREVIEW = 1500

PY_WRAPPERS = {
    "if_statement", "try_statement", "with_statement", "block",
    "else_clause", "elif_clause", "except_clause", "finally_clause",
}
JS_FUNCS = {"function_declaration", "generator_function_declaration"}
JS_CLASSES = {"class_declaration", "abstract_class_declaration"}
JS_VALUE_FUNCS = {"arrow_function", "function_expression", "function"}

_parsers: dict[str, Parser] = {}


def get_parser(lang: str) -> Parser:
    if lang not in _parsers:
        factory = {
            "python": tspython.language,
            "javascript": tsjs.language,
            "typescript": tsts.language_typescript,
            "tsx": tsts.language_tsx,
        }[lang]
        _parsers[lang] = Parser(Language(factory()))
    return _parsers[lang]


def text_of(node, src: bytes) -> str:
    return src[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def name_of(node, src: bytes) -> str | None:
    name = node.child_by_field_name("name")
    return text_of(name, src) if name is not None else None


def qualify(prefix: str, name: str) -> str:
    return f"{prefix}.{name}" if prefix else name


def make_unit(kind: str, symbol: str, node, src: bytes, limit: int | None = None) -> dict:
    text = text_of(node, src).replace("\x00", "")
    if limit:
        text = text[:limit]
    return {
        "kind": kind,
        "symbol": symbol,
        "start_line": node.start_point[0] + 1,
        "end_line": node.end_point[0] + 1,
        "text": text,
    }


def walk_python(node, src: bytes, prefix: str, out: list) -> None:
    for child in node.children:
        if child.type in PY_WRAPPERS:
            walk_python(child, src, prefix, out)
            continue
        target = child
        if child.type == "decorated_definition":
            target = child.child_by_field_name("definition")
            if target is None:
                continue
        name = name_of(target, src)
        if not name:
            continue
        if target.type == "function_definition":
            out.append(make_unit("function", qualify(prefix, name), child, src))
        elif target.type == "class_definition":
            symbol = qualify(prefix, name)
            out.append(make_unit("class", symbol, child, src, CLASS_PREVIEW))
            body = target.child_by_field_name("body")
            if body is not None:
                walk_python(body, src, symbol, out)


def walk_js(node, src: bytes, prefix: str, out: list) -> None:
    for child in node.children:
        kind = child.type
        if kind in JS_FUNCS:
            name = name_of(child, src)
            if name:
                out.append(make_unit("function", qualify(prefix, name), child, src))
        elif kind == "method_definition":
            name = name_of(child, src)
            if name:
                out.append(make_unit("method", qualify(prefix, name), child, src))
        elif kind in JS_CLASSES:
            name = name_of(child, src)
            if name:
                symbol = qualify(prefix, name)
                out.append(make_unit("class", symbol, child, src, CLASS_PREVIEW))
                body = child.child_by_field_name("body")
                if body is not None:
                    walk_js(body, src, symbol, out)
        elif kind in ("lexical_declaration", "variable_declaration"):
            declarators = [c for c in child.children if c.type == "variable_declarator"]
            for decl in declarators:
                value = decl.child_by_field_name("value")
                name = name_of(decl, src)
                if value is not None and value.type in JS_VALUE_FUNCS and name:
                    anchor = child if len(declarators) == 1 else decl
                    out.append(make_unit("function", qualify(prefix, name), anchor, src))
        elif kind == "export_statement":
            walk_js(child, src, prefix, out)


def extract_units(lang: str, src: bytes) -> list[dict]:
    tree = get_parser(lang).parse(src)
    out: list[dict] = []
    if lang == "python":
        walk_python(tree.root_node, src, "", out)
    else:
        walk_js(tree.root_node, src, "", out)
    return out