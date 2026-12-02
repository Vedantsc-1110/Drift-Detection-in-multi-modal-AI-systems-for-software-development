"""Static OFBiz controller, servlet mapping and Gradle dependency readers."""

import re

from ..facts import base_prov, make_fact, uri
from ..provenance import localname
from .java_ast import call_parts, node_text, parse_tree, source_position, static_string

CTRL_METHOD = "xml-attribute-read"
GRADLE_METHOD = "gradle-dependency-read"
REF_METHOD = "xml-literal-reference"
_SERVICE_EVENTS = {"service", "service-multi"}
_COORDINATE = re.compile(r"[^:\s]+:[^:\s]+(?::[^:\s]+){0,2}")


def parse_controller(path, ctx):
    """Read local request, event and view declarations without expanding includes."""
    facts, candidates = [], []
    root = ctx.tree.getroot()
    relpath = ctx.artifact.relpath
    views = {}

    def emit(kind, element, props):
        prov = base_prov(ctx, element, CTRL_METHOD)
        fact_id = uri(kind, relpath, prov["xpath"])
        facts.append(make_fact(kind, fact_id, props, prov))
        return fact_id

    def edge(source, predicate, target, element):
        emit("edge", element, {"from": source, "predicate": predicate, "to": target})

    for element in root:
        tag = localname(element)
        if tag == "view-map" and element.get("name"):
            name = element.get("name")
            view = emit("controller_view", element, dict(element.attrib))
            views.setdefault(name, []).append(view)
            page = element.get("page", "")
            if page.split("#", 1)[0].endswith((".ftl", ".ftlh")):
                candidates.append({"from": view, "edge": "referencesTemplate", "to_kind": "template", "to_name": page,
                                   "via": "controller-view", "prov": base_prov(ctx, element, REF_METHOD)})
        elif tag == "include" and element.get("location"):
            emit("controller_include", element, {"name": element.get("location")})

    for req in root:
        if localname(req) != "request-map" or not req.get("uri"):
            continue
        events = [child for child in req if localname(child) == "event"]
        responses = [child for child in req if localname(child) == "response"]
        event = events[-1] if events else None
        route = emit("route", req, {"uri": req.get("uri"), "component": ctx.component_name,
                                   "event_type": event.get("type", "") if event is not None else "",
                                   "event_invoke": event.get("invoke", "") if event is not None else "",
                                   "responses": [dict(child.attrib) for child in responses]})
        for child in events:
            event_id = emit("controller_event", child, dict(child.attrib))
            edge(route, "hasEvent", event_id, child)
            service = child.get("invoke", "")
            if child.get("type") in _SERVICE_EVENTS and service:
                for owner in (route, event_id):
                    candidates.append({"from": owner, "edge": "referencesService", "to_kind": "service",
                                       "to_name": service, "via": "controller-event",
                                       "prov": base_prov(ctx, child, REF_METHOD)})
        for child in responses:
            response = emit("controller_response", child, dict(child.attrib))
            edge(route, "hasResponse", response, child)
            if child.get("type") == "view" and child.get("value"):
                name = child.get("value")
                targets = views.get(name, [])
                edge(response, "rendersView", targets[0] if len(targets) == 1 else name, child)
    return facts, candidates


def parse_web_xml(path, ctx):
    """Keep servlet names and URL patterns exactly as declared in web.xml."""
    facts = []
    for mapping in ctx.tree.getroot():
        if localname(mapping) != "servlet-mapping":
            continue
        servlet = next(((child.text or "").strip() for child in mapping if localname(child) == "servlet-name"), "")
        for child in mapping:
            if localname(child) == "url-pattern" and child.text and child.text.strip():
                prov = base_prov(ctx, child, CTRL_METHOD)
                facts.append(make_fact("url_pattern", uri("url-pattern", ctx.artifact.relpath, prov["xpath"]),
                                       {"uri": child.text.strip(), "servlet": servlet}, prov))
    return facts, []


def _named_strings(source, args):
    return {node_text(source, arg.child_by_field_name("key")): static_string(source, arg.child_by_field_name("value"))
            for arg in args if arg.type in {"named_argument", "map_entry"}}


def _dependency(source, args):
    if not args:
        return "", ""
    first = args[0]
    value = static_string(source, first)
    if _COORDINATE.fullmatch(value):
        return "external", value
    if first.type == "method_invocation":
        name, receiver, nested = call_parts(source, first, True)
        if not receiver and name == "project":
            return "project", _named_strings(source, nested).get("path") or (static_string(source, nested[0]) if nested else "")
        if not receiver and name in {"platform", "enforcedPlatform", "testFixtures"}:
            return _dependency(source, nested)
    named = _named_strings(source, first.named_children if first.type == "map_literal" else args)
    if named.get("group") and named.get("name") and ("version" not in named or named["version"]):
        return "external", ":".join(filter(None, (named["group"], named["name"], named.get("version"))))
    return "", ""


def parse_gradle(path, ctx):
    """Parse literal dependencies in Gradle's Groovy DSL without evaluating builds."""
    source = path.read_bytes()
    tree = parse_tree(source, groovy=True)
    root = tree.root_node
    if root.has_error:
        ctx.warnings.append("Gradle grammar recovered syntax errors; extracted facts may be incomplete")
    facts = []
    line_breaks = [index for index, byte in enumerate(source) if byte == 10]
    module = ctx.component_name
    relpath = ctx.artifact.relpath

    def visit(node, in_dependencies=False):
        if node.is_error or node.is_missing:
            return
        if node.type in {"method_invocation", "command_chain"}:
            name, receiver, args = call_parts(source, node, True)
            if name == "dependencies" and not receiver:
                in_dependencies = True
            elif in_dependencies and name and not receiver:
                kind, target = _dependency(source, args)
                # The Groovy grammar can split command syntax "api project(...)"
                # into sibling expressions. Keep the same-line declaration together.
                if name == "project" and node.parent.type == "expression_statement":
                    prev = node.parent.prev_named_sibling
                    if prev and prev.type == "expression_statement":
                        gap = source[prev.end_byte:node.start_byte]
                        if gap and b"\n" not in gap and not gap.strip() and prev.named_children[0].type == "identifier":
                            name = node_text(source, prev.named_children[0])
                            kind = "project"
                            target = _named_strings(source, args).get("path") or (static_string(source, args[0]) if args else "")
                if kind == "project" and name == "project":
                    target = ""
                if target:
                    prov = base_prov(ctx, method=GRADLE_METHOD)
                    line, column = source_position(line_breaks, node.start_byte)
                    prov.update(line=line, column=column)
                    fact_id = uri("dependency", relpath, str(node.start_byte))
                    facts.append(make_fact("module_dependency", fact_id, {"module": module, "configuration": name,
                                                                          "depends_on": target, "dependency_kind": kind}, prov))
                    return
        for child in node.named_children:
            visit(child, in_dependencies)

    visit(root)
    return facts, []


def parse(path, ctx):
    return parse_gradle(path, ctx) if path.suffix == ".gradle" else parse_controller(path, ctx)
