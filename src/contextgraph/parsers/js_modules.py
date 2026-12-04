"""Extract literal module references from JavaScript and TypeScript syntax trees."""

from functools import lru_cache
import posixpath

from tree_sitter import Language, Parser

EXTENSIONS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
SOURCE_SUBSTITUTIONS = {".js": (".ts", ".tsx"), ".jsx": (".tsx",),
                        ".mjs": (".mts",), ".cjs": (".cts",)}


@lru_cache(maxsize=3)
def _language(dialect):
    if dialect == "javascript":
        from tree_sitter_javascript import language
    elif dialect == "tsx":
        from tree_sitter_typescript import language_tsx as language
    else:
        from tree_sitter_typescript import language_typescript as language
    return Language(language())


def _label(node, target):
    if node.type == "call_expression":
        return ("requires " if node.child_by_field_name("function").text == b"require" else "dynamically imports ") + target
    if node.type == "import_require_clause":
        return "requires " + target
    action = "re-exports" if node.type == "export_statement" else "imports"
    if any(child.type == "type" for child in node.children):
        action = "re-exports types" if action == "re-exports" else "imports types"
    bindings = []
    for clause in node.named_children:
        if clause.type not in {"import_clause", "export_clause", "namespace_export"}:
            continue
        if clause.type == "namespace_export":
            bindings.extend("* as " + item.text.decode("utf-8", errors="replace") for item in clause.named_children)
        for child in clause.named_children:
            if child.type == "identifier":
                bindings.append(child.text.decode("utf-8", errors="replace"))
            elif child.type == "namespace_import":
                bindings.extend("* as " + item.text.decode("utf-8", errors="replace") for item in child.named_children)
            elif child.type == "export_specifier" or child.type == "named_imports":
                entries = [child] if child.type == "export_specifier" else child.named_children
                for item in entries:
                    name = item.child_by_field_name("name")
                    if name is not None:
                        bindings.append(name.text.decode("utf-8", errors="replace")[:40])
    if bindings:
        return action + " " + ", ".join(bindings[:2]) + (f" +{len(bindings) - 2}" if len(bindings) > 2 else "")
    if action.startswith("re-exports"):
        return action + " all from " + target
    return "loads styles " + target if target.lower().endswith((".css", ".scss", ".sass", ".less")) else "loads " + target


def module_references(data, suffix):
    """Read literal import, re-export, and require locations without executing code."""
    dialect = "tsx" if suffix == ".tsx" else "typescript" if suffix in {".ts", ".mts", ".cts"} else "javascript"
    parser = Parser(_language(dialect))
    root = parser.parse(data).root_node
    references = []
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(reversed(node.named_children))
        source = None
        if node.type in {"import_statement", "export_statement", "import_require_clause"}:
            source = node.child_by_field_name("source")
        elif node.type == "call_expression":
            function = node.child_by_field_name("function")
            arguments = node.child_by_field_name("arguments")
            if function and function.type in {"identifier", "import"} and function.text in {b"require", b"import"}:
                values = [arg for arg in arguments.named_children if arg.type != "comment"] if arguments else []
                if values and (len(values) == 1 or function.type == "import"):
                    source = values[0]
        if source is None or source.type != "string" or source.has_error:
            continue
        text = source.text
        if len(text) < 3 or text[0] != text[-1] or bytes((92,)) in text:
            continue
        specifier = text[1:-1].decode("utf-8", errors="replace")
        if specifier.startswith(("./", "../")):
            references.append({"specifier": specifier, "line": source.start_point.row + 1,
                               "label": _label(node, posixpath.basename(specifier.rstrip("/")))[:120]})
    return references


def resolve_modules(path, references, available):
    """Resolve repository-relative references with an unambiguous tracked target."""
    for reference in references:
        specifier = reference["specifier"]
        stem = posixpath.normpath(posixpath.join(posixpath.dirname(path), specifier))
        if stem == ".." or stem.startswith("../"):
            continue
        if stem in available and not specifier.endswith("/"):
            target = stem
        else:
            name, extension = posixpath.splitext(stem)
            candidates = [name + suffix for suffix in SOURCE_SUBSTITUTIONS.get(extension, ())]
            if not extension or specifier.endswith("/"):
                for suffix in EXTENSIONS:
                    if not specifier.endswith("/"):
                        candidates.append(stem + suffix)
                    candidates.append(posixpath.join(stem, "index" + suffix))
            matches = [candidate for candidate in candidates if candidate in available]
            if len(matches) != 1:
                continue
            target = matches[0]
        if target != path:
            yield target, reference["line"]
