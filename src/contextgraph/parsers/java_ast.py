"""Static JVM source extraction with separate Java and Groovy grammars."""

from bisect import bisect_right
from functools import lru_cache
from threading import local

from ..facts import base_prov, make_fact, uri

_CLASSES = {"class_declaration", "interface_declaration", "enum_declaration",
            "record_declaration", "annotation_type_declaration", "trait_declaration"}
_METHODS = {"method_declaration", "constructor_declaration", "compact_constructor_declaration"}
_SERVICE_CALLS = {"runSync", "runSyncIgnore", "runAsync", "runAsyncWait", "runService"}
_parsers = local()


@lru_cache
def _language(groovy):
    from tree_sitter import Language

    if groovy:
        import dekobon_tree_sitter_groovy as grammar
    else:
        import tree_sitter_java as grammar
    return Language(grammar.language())


def parse_tree(source, *, groovy=False):
    from tree_sitter import Parser

    parsers = getattr(_parsers, "by_language", None)
    if parsers is None:
        _parsers.by_language = parsers = {}
    if groovy not in parsers:
        parsers[groovy] = Parser(_language(groovy))
    return parsers[groovy].parse(source)


def node_text(source, node):
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace") if node is not None else ""


def static_string(source, node):
    """Accept plain string literals and reject interpolation and compound expressions."""
    if node is None or node.type not in {"string_literal", "gstring_literal"}:
        return ""
    value = node_text(source, node)
    if len(value) < 2 or value[0] not in ("'", '"') or value[-1] != value[0]:
        return ""
    if value.startswith(value[0] * 3) or (node.type == "gstring_literal" and "$" in value):
        return ""
    if any("interpol" in child.type for child in node.named_children):
        return ""
    return value[1:-1]


def call_parts(source, node, groovy):
    if groovy:
        function = node.child_by_field_name("function") or node.child_by_field_name("receiver")
        receiver = function.child_by_field_name("object") if function else None
        name = (function.child_by_field_name("field") or function.child_by_field_name("property")
                if receiver is not None else function)
        if name is None or name.type != "identifier":
            return "", "", []
        args = node.child_by_field_name("arguments")
        return node_text(source, name), node_text(source, receiver), args.named_children if args else node.children_by_field_name("argument")
    name = node.child_by_field_name("name")
    receiver = node.child_by_field_name("object")
    args = node.child_by_field_name("arguments")
    return node_text(source, name), node_text(source, receiver), args.named_children if args else []


def source_position(line_breaks, offset):
    index = bisect_right(line_breaks, offset - 1)
    line_start = line_breaks[index - 1] + 1 if index else 0
    return index + 1, offset - line_start + 1


def node_position(node):
    row, column = node.start_point
    return row + 1, column + 1


def parse_source(path, ctx):
    """Extract declarations, call sites, and explicit references without executing source."""
    groovy = path.suffix.lower() == ".groovy"
    source = ctx.read_bytes(path)
    tree = parse_tree(source, groovy=groovy)
    root = tree.root_node
    method = "tree-sitter-groovy" if groovy else "tree-sitter-java"
    if root.has_error:
        ctx.warnings.append(f"{method} recovered syntax errors; extracted facts may be incomplete")
    language = "groovy" if groovy else "java"
    facts, candidates = [], []
    relpath = ctx.artifact.relpath
    class_ids = []
    import_facts = []
    package = next((node for node in root.named_children if node.type == "package_declaration"), None)
    package_name = node_text(source, package.child_by_field_name("name") or package.named_children[0]) if package else ""

    def emit(kind, node, **props):
        line, column = node_position(node)
        site = f"{line}:{column}"
        fact_id = uri(kind, relpath, site)
        prov = base_prov(ctx, method=method)
        prov.update(line=line, column=column)
        facts.append(make_fact(kind, fact_id, {**props, "language": language}, prov))
        return fact_id

    def edge(owner, predicate, target, node):
        if not owner or not target:
            return
        fact_id = emit("edge", node, predicate=predicate, **{"from": owner, "to": target})
        facts[-1]["id"] = f"{fact_id}/{predicate}/{target}"

    def walk(node, class_name="", class_id="", method_name="", method_id=""):
        if node.is_error or node.is_missing:
            return
        kind = node.type
        if kind == "import_declaration":
            name = node.child_by_field_name("name")
            if name is None:
                name = next((child for child in node.named_children
                             if child.type in {"scoped_identifier", "identifier"}), None)
            value = node_text(source, name)
            if value:
                if node_text(source, node).split(" as ", 1)[0].rstrip("; \n").endswith(".*"):
                    value += ".*"
                import_facts.append((node, emit("java_import", node, **{
                    "import": value, "alias": node_text(source, node.child_by_field_name("alias")),
                    "static": any(child.type == "static" for child in node.children),
                })))
            return

        if kind in _CLASSES:
            name = node_text(source, node.child_by_field_name("name"))
            if name:
                class_name = f"{class_name}.{name}" if class_name else name
                qualified = f"{package_name}.{class_name}" if package_name else class_name
                class_id = emit("java_class", node, name=name, qualified_name=qualified)
                class_ids.append(class_id)
                method_name = method_id = ""
                for clause in node.named_children:
                    if clause.type in {"superclass", "super_interfaces", "extends_interfaces"}:
                        types = clause.named_children
                        if len(types) == 1 and types[0].type == "type_list":
                            types = types[0].named_children
                        for target in types:
                            edge(class_id, "classDependency", node_text(source, target), target)

        elif kind in _METHODS:
            name = node_text(source, node.child_by_field_name("name"))
            if name:
                parameters = node.child_by_field_name("parameters")
                params = []
                for param in parameters.named_children if parameters else []:
                    param_name = param.child_by_field_name("name")
                    vararg = param.type in {"spread_parameter", "varargs_parameter"}
                    if vararg and param_name is None:
                        declaration = next((c for c in param.named_children if c.type == "variable_declarator"), None)
                        param_name = declaration.child_by_field_name("name") if declaration else None
                    if param_name is not None:
                        param_type = param.child_by_field_name("type")
                        if vararg and param_type is None:
                            param_type = next((c for c in param.named_children
                                               if c.type not in {"modifiers", "variable_declarator"}), None)
                        suffix = "..." if vararg else node_text(source, param.child_by_field_name("dimensions"))
                        params.append({"name": node_text(source, param_name), "type": node_text(source, param_type) + suffix})
                method_name = name
                method_id = emit("java_method", node, name=name, **{"class": class_name}, params=params,
                                 return_type=node_text(source, node.child_by_field_name("type") or node.child_by_field_name("return_type")))
                edge(class_id, "hasMethod", method_id, node)

        elif kind in {"method_invocation", "command_chain"}:
            callee, receiver, args = call_parts(source, node, groovy)
            if callee:
                call_id = emit("java_call", node, caller_class=class_name, caller_method=method_name,
                               callee=callee, receiver=receiver)
                edge(method_id, "hasCall", call_id, node)
                literal = static_string(source, args[0]) if args and callee in _SERVICE_CALLS else ""
                if groovy and callee == "run" and not receiver:
                    service = next((arg.child_by_field_name("value") for arg in args
                                    if arg.type == "named_argument" and
                                    node_text(source, arg.child_by_field_name("key")) == "service"), None)
                    literal = static_string(source, service)
                if literal:
                    line, column = node_position(node)
                    prov = dict(base_prov(ctx, method=method), line=line, column=column)
                    candidates.append({"from": call_id, "to_kind": "service", "to_name": literal,
                                       "edge": "referencesService", "via": "literal-service-call", "prov": prov})

        for child in node.named_children:
            walk(child, class_name, class_id, method_name, method_id)

    walk(root)
    for node, import_id in import_facts:
        for class_id in class_ids:
            edge(class_id, "usesImport", import_id, node)
    return facts, candidates


parse = parse_source
