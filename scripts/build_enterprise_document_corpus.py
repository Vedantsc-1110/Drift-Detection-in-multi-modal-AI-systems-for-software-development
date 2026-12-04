"""Render the authored corpus additions and index the 34 unique documents."""

from __future__ import annotations

import argparse
from os.path import relpath
from pathlib import Path

import reportlab
import yaml
from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

DATASET = Path(__file__).resolve().parent.parent / "dataset"
CORPUS = DATASET / "enterprise-documents"
BANNER = "SYNTHETIC RESEARCH DATA — Meridian Retail Group (fictional)"


def metadata(spec):
    return f"{spec['id']} | Owner: {spec['owner']} | Related documents: {', '.join(spec['related'])}"


def make_docx(path, spec):
    doc = Document()
    doc.core_properties.title = spec["title"]
    doc.add_heading(spec["title"], 0)
    doc.add_paragraph(BANNER)
    doc.add_paragraph(metadata(spec))
    for index, section in enumerate(spec["sections"], 1):
        doc.add_heading(f"{index}. {section['heading']}", level=1)
        for paragraph in section["paragraphs"]:
            doc.add_paragraph(paragraph)
    doc.save(path)


def make_pdf(path, spec):
    canvas = Canvas(str(path), pagesize=A4, invariant=True, pageCompression=True)
    canvas.setTitle(spec["title"])
    width, height = A4
    margin, cursor = 55, height - 55

    def block(text, size, spacing):
        nonlocal cursor
        for line in simpleSplit(text, "Corpus", size, width - 2 * margin):
            if cursor < margin:
                canvas.showPage()
                cursor = height - margin
            canvas.setFont("Corpus", size)
            canvas.drawString(margin, cursor, line)
            cursor -= size + 5
        cursor -= spacing

    block(spec["title"], 18, 10)
    block(BANNER, 10, 3)
    block(metadata(spec), 9, 16)
    for index, section in enumerate(spec["sections"], 1):
        if index == spec.get("page_break_before"):
            canvas.showPage()
            cursor = height - margin
        block(f"{index}. {section['heading']}", 13, 4)
        for paragraph in section["paragraphs"]:
            block(paragraph, 11, 8)
    canvas.save()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=CORPUS)
    args = parser.parse_args(argv)
    output = args.out
    # ReportLab ships Bitstream Vera, including the glyphs used in the corpus.
    pdfmetrics.registerFont(TTFont("Corpus", str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf")))
    old = yaml.safe_load((DATASET / "synthetic-enterprise/dataset-manifest.yaml").read_text())["documents"]
    additions = yaml.safe_load((CORPUS / "additions.yaml").read_text())["documents"]
    categories = {"R": "software-requirements", "D": "technical-design", "P": "operational-policy",
                  "S": "operational-policy"}
    documents = [
        {"id": item["id"], "title": item["title"],
         "category": "architecture-document" if item["id"] == "S05" else categories[item["id"][0]],
         "path": Path(relpath(DATASET / "synthetic-enterprise" / (item["file"] + ".docx"), output)).as_posix()}
        for item in old
    ]
    for spec in additions:
        filename = f"{spec['id']}.{spec['format']}"
        destination = output / "documents" / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        render = make_docx if spec["format"] == "docx" else make_pdf
        render(destination, spec)
        documents.append({"id": spec["id"], "title": spec["title"], "category": spec["category"],
                          "related": spec["related"], "path": "documents/" + filename})
    manifest = {"synthetic": True, "document_count": len(documents), "documents": documents}
    (output / "manifest.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"{len(documents)} corpus documents ({len(additions)} additions rendered)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
