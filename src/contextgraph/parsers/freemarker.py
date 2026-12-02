"""Static FreeMarker dependencies and simple data-model references."""

import re

from ..facts import base_prov, make_fact, uri
from .java_ast import source_position

_TOKEN = re.compile(
    r"(?P<comment><#--.*?(?:-->|$)|\[#--.*?(?:--\]|$))"
    r"|(?P<raw><#noparse\b[^>]*>.*?(?:</#noparse\s*>|$)|\[#noparse\b[^\]]*\].*?(?:\[/#noparse\s*\]|$))"
    r"""|(?P<directive>[<\[]\#(?P<directive_kind>include|import)\s+(?P<template>"[^"\n]*"|'[^'\n]*')(?=\s*(?:[>\]]|as\s+|\w+\s*=)))"""
    r"""|(?P<service>[<\[]@(?:\w+\.)*(?:runService|service)\b[^<>\[\]]*?\b(?:serviceName|service-name|name)\s*=\s*(?P<service_name>"[^"\n]*"|'[^'\n]*'))"""
    r"|(?P<field>\$\{\s*(?P<field_name>[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*(?=[!?}]))",
    re.DOTALL,
)


def parse(path, ctx):
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return [], []
    relpath = ctx.artifact.relpath
    template_id = uri("template", relpath)
    newlines = [match.start() for match in re.finditer("\n", text)]
    prov = base_prov(ctx, method="freemarker-static")
    facts = [make_fact("template", template_id, {"name": relpath}, dict(prov, line=1))]
    candidates = []
    for match in _TOKEN.finditer(text):
        line, column = source_position(newlines, match.start())
        site = dict(prov, line=line, column=column)
        if match.group("directive"):
            target = match.group("template")[1:-1]
            if target and "$" not in target:
                candidates.append({"from": template_id, "to_kind": "template", "to_name": target,
                                   "edge": "includesTemplate" if match.group("directive_kind") == "include" else "referencesTemplate",
                                   "via": "freemarker-directive", "prov": site})
        elif match.group("service"):
            name = match.group("service_name")[1:-1]
            if re.fullmatch(r"[\w.-]+", name):
                candidates.append({"from": template_id, "to_kind": "service", "to_name": name,
                                   "edge": "referencesService", "via": "freemarker-directive", "prov": site})
        elif match.group("field"):
            fact_id = uri("template-field", relpath, str(match.start()))
            facts.append(make_fact("edge", fact_id, {"from": template_id, "predicate": "referencesField",
                                                     "to": match.group("field_name")}, site))
    return facts, candidates


def parse_widget(path, ctx):
    """Read literal template references in the OFBiz widget vocabulary."""
    facts, candidates = [], []
    for element in ctx.tree.getroot().iter():
        tag = element.tag
        if not isinstance(tag, str) or tag.rsplit("}", 1)[-1] not in {"html-template", "html-template-decorator", "include-template"}:
            continue
        target = element.get("location", "")
        if not target or "$" in target:
            continue
        prov = base_prov(ctx, element, "xml-literal-reference")
        fact_id = uri("template-reference", ctx.artifact.relpath, prov["xpath"])
        facts.append(make_fact("template_reference", fact_id, {"name": target}, prov))
        candidates.append({"from": fact_id, "to_kind": "template", "to_name": target,
                           "edge": "referencesTemplate", "via": "widget-template", "prov": prov})
    return facts, candidates
