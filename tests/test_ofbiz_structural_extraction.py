"""Regression checks for the externally configurable OFBiz contract pipeline."""

import json

import pytest
from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF, RDFS

from contextgraph.contract_pipeline import main, run
from contextgraph.parsers import freemarker, gradle_controller, java_ast
from contextgraph.provenance import ParseContext, artifact_for, parse_xml
from contextgraph.triple_builder import CTX


def _file(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _context(root, path, *, xml=False):
    ctx = ParseContext(root, "fixture", artifact_for(root, path, "fixture"), parse_xml(path) if xml else None)
    ctx.component_name = "order"
    return ctx


@pytest.fixture
def ofbiz(tmp_path):
    root = tmp_path / "ofbiz"
    for component, service in (("order", "findOrders"), ("accounting", "createInvoice"), ("party", "getParty")):
        _file(root, f"applications/{component}/servicedef/services_{component}.xml",
              f'<services>\n<service name="{service}" engine="java">\n'
              '<attribute name="id" type="String" mode="IN"/>\n</service>\n</services>')
    _file(root, "applications/order/servicedef/duplicates.xml",
          '<services><service name="findOrders" engine="java"/></services>')
    _file(root, "applications/order/entitydef/custom.xml",
          '<entitymodel><entity entity-name="LocalOrder"><field name="id" type="id"/></entity></entitymodel>')
    _file(root, "applications/datamodel/entitydef/order-entitymodel.xml",
          '<entitymodel>\n<entity entity-name="OrderHeader"><field name="orderId" type="id"/>'
          '<prim-key field="orderId"/></entity>\n</entitymodel>')
    _file(root, "applications/accounting/entitydef/eecas.xml",
          '<entity-eca><eca entity="OrderHeader" operation="create" event="return">'
          '<action service="createInvoice" mode="sync"/></eca></entity-eca>')
    _file(root, "applications/order/testdef/eecas.xml",
          '<entity-eca><eca entity="LocalOrder" operation="store" event="return">'
          '<condition field-name="id" operator="is-not-empty"/>'
          '<action service="findOrders" mode="sync"/></eca></entity-eca>')
    _file(root, "applications/order/webapp/order/WEB-INF/controller.xml", """<site-conf>
<request-map uri="orders"><event type="service" invoke="findOrders"/>
<response name="success" type="view" value="orders"/></request-map>
<view-map name="orders" type="ftl" page="component://order/template/orders.ftl"/>
</site-conf>""")
    _file(root, "applications/accounting/webapp/ap/WEB-INF/controller.xml",
          '<site-conf><request-map uri="orders"><event type="service-multi" invoke="outsideScope"/></request-map></site-conf>')
    _file(root, "applications/order/webapp/order/WEB-INF/web.xml", """
<web-app xmlns="https://jakarta.ee/xml/ns/jakartaee">
    <servlet-mapping><servlet-name>ControlServlet</servlet-name><url-pattern>/control/*</url-pattern></servlet-mapping>
</web-app>""")
    _file(root, "applications/order/template/orders.ftl", '<#include "row.ftl">\n${order.orderId}')
    _file(root, "applications/order/template/row.ftl", '<p>${parameters.orderId}</p>')
    _file(root, "applications/order/widget/OrderScreens.xml", """
<screens><screen name="orders"><section><widgets>
<html-template location="component://order/template/orders.ftl"/>
</widgets></section></screen></screens>""")
    _file(root, "applications/party/ofbiz-component.xml", '<ofbiz-component name="party"/>')
    _file(root, "applications/order/build.gradle", "dependencies { implementation(project(':applications:party')) }")
    _file(root, "dependencies.gradle", "dependencies { implementation 'org.example:shared:1.0' }")
    _file(root, "applications/product/servicedef/services.xml", '<services><service name="excludeMe"/></services>')
    return root


def test_checkout_scope_provenance_and_duplicate_observations(ofbiz, tmp_path, monkeypatch):
    monkeypatch.setenv("OFBIZ_ROOT", str(ofbiz))
    out = tmp_path / "results"
    assert main(["--out", str(out)]) == 0
    manifest = json.loads((out / "contract-manifest.json").read_text())
    assert manifest["errors"] == []
    assert {"order", "accounting", "party"} <= {file["component"] for file in manifest["files"]}
    assert manifest["counts"]["service"] == 4
    graph = Graph().parse(out / "ofbiz_structural.ttl")
    service = CTX["Service/findOrders"]
    observations = set(graph.subjects(PROV.specializationOf, service))
    assert len(observations) == 2
    assert {str(graph.value(obs, PROV.hadPrimarySource)).split("/")[-1] for obs in observations} == {
        "services_order.xml", "duplicates.xml",
    }
    assert {graph.value(obs, CTX.atLine).toPython() for obs in observations} == {1, 2}
    assert all(graph.value(obs, CTX.sourceXPath) == Literal("/services/service") for obs in observations)
    assert all(graph.value(obs, CTX.extractionMethod) == Literal("xml-attribute-read") for obs in observations)
    assert all(len(str(graph.value(obs, CTX.sourceHash))) == 64 for obs in observations)
    assert (CTX["Entity/OrderHeader"], CTX.hasField, CTX["Field/OrderHeader/orderId"]) in graph
    assert set(graph.objects(None, CTX.triggeredOnEntity)) == {CTX["Entity/OrderHeader"], CTX["Entity/LocalOrder"]}
    assert (CTX["BuildModule/order"], CTX.dependsOn, CTX["BuildModule/party"]) in graph
    assert (CTX["BuildModule/ofbiz"], CTX.dependsOn, Literal("org.example:shared:1.0")) in graph
    other_root = tmp_path / "elsewhere"
    other_root.mkdir()
    with pytest.raises(ValueError, match="no supported source files"):
        run(other_root, out)  # explicit root overrides OFBIZ_ROOT


def test_controller_view_and_template_relationships(ofbiz, tmp_path):
    out = tmp_path / "view"
    run(ofbiz, out)
    graph = Graph().parse(out / "ofbiz_structural.ttl")
    routes = set(graph.subjects(RDF.type, CTX.Route))
    assert len(routes) == 2
    order = next(route for route in routes if (route, CTX.referencesService, CTX["Service/findOrders"]) in graph)
    assert any((route, CTX.referencesService, Literal("outsideScope")) in graph for route in routes)
    event = graph.value(order, CTX.hasEvent)
    assert graph.value(event, CTX.sourceXPath) == Literal("/site-conf/request-map/event")
    response = graph.value(order, CTX.hasResponse)
    view = graph.value(response, CTX.rendersView)
    template = CTX["Template/applications/order/template/orders.ftl"]
    assert (view, CTX.referencesTemplate, template) in graph
    assert (template, CTX.includesTemplate, CTX["Template/applications/order/template/row.ftl"]) in graph
    assert (template, CTX.referencesField, Literal("order.orderId")) in graph
    pattern = next(graph.subjects(RDF.type, CTX.UrlPattern))
    assert graph.value(pattern, CTX.uri) == Literal("/control/*")
    assert graph.value(pattern, CTX.servletName) == Literal("ControlServlet")
    assert any((ref, CTX.referencesTemplate, template) in graph for ref in graph.subjects(RDF.type, CTX.TemplateReference))


def test_java_fields_imports_call_sites_and_overloads(tmp_path):
    path = _file(tmp_path, "Order.java", """package demo;
import java.util.*;
import static demo.Utils.help;
class Order extends Base implements Runnable {
    void place(String name) { dispatcher.runSync("findOrders", Map.of()); help(); help(); }
    void place(String... names) { dispatcher.runSync(names[0], Map.of()); }
}""")
    facts, references = java_ast.parse(path, _context(tmp_path, path))
    assert {(f["props"]["import"], f["props"]["static"]) for f in facts if f["kind"] == "java_import"} == {
        ("java.util.*", False), ("demo.Utils.help", True),
    }
    methods = [f for f in facts if f["kind"] == "java_method"]
    assert len({f["id"] for f in methods}) == 2
    assert {f["props"]["params"][0]["type"] for f in methods} == {"String", "String..."}
    assert {f["props"]["to"] for f in facts if f["props"].get("predicate") == "classDependency"} == {"Base", "Runnable"}
    calls = [f for f in facts if f["props"].get("callee") == "help"]
    assert len(calls) == len({f["prov"]["column"] for f in calls}) == 2
    assert [ref["to_name"] for ref in references] == ["findOrders"]


def test_groovy_scripts_and_quoted_service_names(tmp_path):
    path = _file(tmp_path, "Order.groovy", """import demo.Helper as H
def search(orderId) {
    dispatcher?.runSync('findOrders', [id: orderId])
    run service: 'createInvoice', with: [id: orderId]
    dispatcher.runSync("order${orderId}", [:])
    orders.collect { it.orderId }
}
search('O-1')
""")
    facts, references = java_ast.parse(path, _context(tmp_path, path))
    assert any(f["props"].get("alias") == "H" for f in facts)
    assert {f["props"]["callee"] for f in facts if f["kind"] == "java_call"} >= {"runSync", "run", "collect", "search"}
    assert {ref["to_name"] for ref in references} == {"findOrders", "createInvoice"}
    assert {fact["prov"]["method"] for fact in facts} == {"tree-sitter-groovy"}


def test_gradle_literal_dependencies_have_separate_declaration_sites(tmp_path):
    path = _file(tmp_path, "build.gradle", """// dependencies { implementation 'wrong:comment:1' }
dependencies {
    implementation project(':applications:party')
    api(
        project(path: ':accounting', configuration: 'default')
    )
    implementation group: 'g', name: 'a', version: '1.0'
    runtimeOnly(platform('g:b:2'))
    testImplementation 'g:a:1.0'
    implementation "g:dynamic:${version}"
}
outside 'wrong:block:1'
""")
    facts, _ = gradle_controller.parse_gradle(path, _context(tmp_path, path))
    assert {(f["props"]["configuration"], f["props"]["dependency_kind"], f["props"]["depends_on"]) for f in facts} == {
        ("implementation", "project", ":applications:party"), ("api", "project", ":accounting"),
        ("implementation", "external", "g:a:1.0"), ("runtimeOnly", "external", "g:b:2"),
        ("testImplementation", "external", "g:a:1.0"),
    }
    assert len(facts) == len({f["id"] for f in facts})


def test_freemarker_excludes_comments_raw_and_dynamic_targets(tmp_path):
    path = _file(tmp_path, "order.ftl", """<#-- <#include "comment.ftl"> ${hidden.field} -->
<#noparse>${raw.field}</#noparse>
[#include "row.ftl"]
<#import "macros.ftl" as m>
<#include "${tenant}.ftl">
<#include "not-static.ftl" + suffix>
<@ofbiz.runService serviceName="findOrders"/>
${order.orderId!""} ${items[index]}
""")
    facts, references = freemarker.parse(path, _context(tmp_path, path))
    assert {(x["edge"], x["to_name"], x["prov"]["line"]) for x in references} == {
        ("includesTemplate", "row.ftl", 3), ("referencesTemplate", "macros.ftl", 4),
        ("referencesService", "findOrders", 7),
    }
    assert {f["props"]["to"] for f in facts if f["kind"] == "edge"} == {"order.orderId"}


@pytest.mark.parametrize("name, parser", [
    ("Empty.java", java_ast.parse), ("empty.groovy", java_ast.parse),
    ("build.gradle", gradle_controller.parse_gradle), ("empty.ftl", freemarker.parse),
])
def test_empty_static_sources_and_missing_file(tmp_path, name, parser):
    path = _file(tmp_path, name, "")
    ctx = _context(tmp_path, path)
    assert parser(path, ctx) == ([], [])
    with pytest.raises(FileNotFoundError):
        parser(path.with_name("missing" + path.suffix), ctx)


def test_malformed_xml_does_not_discard_other_files(ofbiz, tmp_path):
    bad = _file(ofbiz, "applications/order/servicedef/bad.xml", "<services><service></services>")
    empty = _file(ofbiz, "applications/order/servicedef/empty.xml", "")
    out = tmp_path / "parse-errors"
    assert main(["--root", str(ofbiz), "--out", str(out)]) == 1
    manifest = json.loads((out / "contract-manifest.json").read_text())
    assert {entry["file"] for entry in manifest["errors"]} == {
        bad.relative_to(ofbiz).as_posix(), empty.relative_to(ofbiz).as_posix(),
    }
    graph = Graph().parse(out / "ofbiz_structural.ttl")
    assert (CTX["Service/createInvoice"], RDFS.label, Literal("createInvoice")) in graph


def test_missing_and_incorrect_roots_are_rejected(tmp_path, monkeypatch):
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="does not exist"):
        run(tmp_path / "missing", out)
    _file(tmp_path, "incomplete/applications/order/servicedef/services.xml", "<services/>")
    monkeypatch.setenv("OFBIZ_ROOT", str(tmp_path / "incomplete"))
    with pytest.raises(ValueError, match="accounting, party"):
        run(None, out)
    assert not out.exists()
