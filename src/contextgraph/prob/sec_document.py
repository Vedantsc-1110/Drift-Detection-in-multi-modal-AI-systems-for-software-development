"""Preserve filing text order and selected inline XBRL evidence from SEC documents."""

from __future__ import annotations

import re

from lxml import html

_BLOCKS = {"article", "br", "div", "h1", "h2", "h3", "h4", "h5", "li", "p", "pre", "section", "table", "tr"}
_SKIP = {"head", "script", "style", "noscript", "ix:header", "ix:hidden"}
_FINANCIAL = {
    "us-gaap:assets", "us-gaap:liabilities", "us-gaap:stockholdersequity",
    "us-gaap:revenuefromcontractwithcustomerexcludingassessedtax", "us-gaap:revenues",
    "us-gaap:salesrevenuenet", "us-gaap:netincomeloss", "us-gaap:operatingincomeloss",
    "us-gaap:netcashprovidedbyusedinoperatingactivities", "us-gaap:earningspersharediluted",
}


def _visible_blocks(root):
    parts = []

    def visit(node):
        tag = node.tag
        if not isinstance(tag, str) or tag in _SKIP or node.get("hidden") is not None:
            return
        style = node.get("style", "").lower().replace(" ", "")
        if "display:none" in style or "visibility:hidden" in style:
            return
        block = tag in _BLOCKS
        if block:
            parts.append("\n\n")
        parts.append(node.text or "")
        for child in node:
            visit(child)
            parts.append(child.tail or "")
        if block:
            parts.append("\n\n")
        elif tag in {"td", "th"}:
            parts.append(" | ")

    visit(root)
    return "\n\n".join(
        block for paragraph in re.split(r"\n[ \t]*\n", "".join(parts))
        if (block := " ".join(paragraph.split()).strip(" |"))
    )


def _financial_facts(root):
    contexts = {}
    units = {}
    for node in root.iter():
        if node.tag in {"xbrli:context", "context"} and node.get("id"):
            period = {}
            dimensional = False
            for child in node.iterdescendants():
                if not isinstance(child.tag, str):
                    continue
                name = child.tag.split(":")[-1]
                if name in {"startdate", "enddate", "instant"}:
                    period[name] = child.text_content().strip()
                dimensional |= name in {"explicitmember", "typedmember", "segment", "scenario"}
            if period and not dimensional:
                contexts[node.get("id")] = period
        elif node.tag in {"xbrli:unit", "unit"} and node.get("id"):
            units[node.get("id")] = [child.text_content().strip() for child in node.iterdescendants()
                                     if child.tag in {"xbrli:measure", "measure"}]
    seen = set()
    for node in root.iter("ix:nonfraction"):
        name, context, unit = (node.get(attr, "") for attr in ("name", "contextref", "unitref"))
        value = " ".join(node.text_content().split())
        key = (name, context, unit, value, node.get("scale", "0"), node.get("sign", ""))
        if name.lower() not in _FINANCIAL or context not in contexts or unit not in units or not value or key in seen:
            continue
        seen.add(key)
        yield {"name": name, "context": context, "unit": unit, "value": value,
               "scale": key[-2], "sign": key[-1], "period": contexts[context],
               "measures": units[unit], "format": node.get("format", ""),
               "decimals": node.get("decimals", "")}


def parse_document(content, primary_url):
    if primary_url.lower().endswith(".txt"):
        return content.decode("utf-8", errors="replace"), []
    root = html.fromstring(content)
    return _visible_blocks(root), list(_financial_facts(root))
