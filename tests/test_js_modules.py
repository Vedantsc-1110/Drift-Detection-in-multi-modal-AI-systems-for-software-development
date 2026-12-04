from contextgraph.parsers.js_modules import module_references, resolve_modules


def test_module_references_read_tsx_and_ignore_non_import_text():
    text = b"""// import {x} from './comment'
import View from './View'
export { item } from '../logic/index.js'
const dependency = require('./bootstrap.cjs');
const lazy = import('./Lazy');
import type { Model } from './types';
import React from 'react';
const content = <div />;
const message = "require('./string')";
const computed = import('./' + name);
"""
    references = module_references(text, ".tsx")
    assert [(item["specifier"], item["line"]) for item in references] == [
        ("./View", 2), ("../logic/index.js", 3), ("./bootstrap.cjs", 4),
        ("./Lazy", 5), ("./types", 6),
    ]
    assert [item["label"] for item in references] == [
        "imports View", "re-exports item", "requires bootstrap.cjs",
        "dynamically imports Lazy", "imports types Model",
    ]


def test_module_resolution_uses_exact_file_or_unique_source():
    refs = [{"specifier": name, "line": index} for index, name in enumerate(
        ("./x", "./styles.css", "../logic/index.js", "./process.js", "./folder/", "../../outside"))]
    available = {"src/x.ts", "src/x.tsx", "src/styles.css", "logic/index.ts", "src/process.js",
                 "src/process.ts", "src/folder/index.ts", "outside.ts"}
    assert list(resolve_modules("src/main.tsx", refs, available)) == [
        ("src/styles.css", 1), ("logic/index.ts", 2), ("src/process.js", 3), ("src/folder/index.ts", 4),
    ]
