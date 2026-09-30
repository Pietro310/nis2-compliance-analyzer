"""Requirements Engine (spec §29): deterministic, documented, testable status logic."""

from __future__ import annotations

import pytest

from app.services.analysis.engine import element_coverage, evaluate

CATALOG = [{"id": "r", "name": "Responsabile"}, {"id": "p", "name": "Periodicità"}, {"id": "e", "name": "Evidenza"}]


def el(name, status, supported=True, cat=None):
    return {"name": name, "status": status, "supported": supported, "catalog_element_id": cat}


def run(llm_status, elements, *, catalog=CATALOG, citations=1, confidence=0.9, source="validated", weak=False,
        issues=()):
    return evaluate(llm_status=llm_status, llm_confidence=confidence, model_elements=elements,
                    catalog_elements=catalog, elements_source=source, company_citations=citations,
                    weak_evidence=weak, output_issue_types=list(issues))


def test_spec_example_missing_periodicity_is_partial_even_if_the_model_says_compliant():
    elements = [el("Responsabile", "FOUND"), el("Periodicità", "MISSING", False), el("Evidenza", "FOUND")]
    r = run("CONFORME", elements)
    assert r.status == "PARZIALE"  # the test must fail if the system concludes CONFORME
    assert r.engine_status == "PARZIALE" and r.coverage == {"COVERED": 2, "MISSING": 1}
    assert r.confidence == 0.5 and "status_corrected" in r.caps
    assert r.review_reasons == ["esito corretto dal Requirements Engine (CONFORME → PARZIALE)"]


def test_all_elements_covered_and_cited_is_compliant():
    r = run("CONFORME", [el("Responsabile", "FOUND"), el("Periodicità", "FOUND"), el("Evidenza", "FOUND")])
    assert r.status == "CONFORME" and not r.rules and r.confidence == 0.9 and not r.review_reasons


def test_found_without_evidence_does_not_count():
    r = run("CONFORME", [el("Responsabile", "FOUND"), el("Periodicità", "FOUND", supported=False),
                         el("Evidenza", "FOUND")])
    assert r.status == "PARZIALE" and r.coverage["UNVERIFIED"] == 1
    assert any("senza evidenza" in x for x in r.rules)


def test_catalog_element_not_assessed_counts_as_missing_and_matching_is_by_id_or_name():
    r = run("CONFORME", [el("responsabile ", "FOUND"), el("Altro nome", "FOUND", cat="e")])
    assert [x["coverage"] for x in r.elements] == ["COVERED", "NOT_ASSESSED", "COVERED"]
    assert r.status == "PARZIALE"


def test_compliant_without_any_verbatim_citation_is_not_determinable():
    r = run("CONFORME", [el("Responsabile", "FOUND"), el("Periodicità", "FOUND"), el("Evidenza", "FOUND")],
            citations=0)
    assert r.status == "NON_DETERMINABILE" and r.confidence == 0.4


@pytest.mark.parametrize(("llm", "cov", "expected"), [
    # llm x engine decision table (docstring of app.services.analysis.engine)
    ("CONFORME", ["FOUND", "FOUND", "FOUND"], "CONFORME"),
    ("CONFORME", ["FOUND", "PARTIAL", "MISSING"], "PARZIALE"),
    ("CONFORME", ["MISSING", "MISSING", "MISSING"], "MANCANTE"),
    ("PARZIALE", ["FOUND", "FOUND", "FOUND"], "PARZIALE"),
    ("PARZIALE", ["FOUND", "MISSING", "MISSING"], "PARZIALE"),
    ("PARZIALE", ["MISSING", "MISSING", "MISSING"], "MANCANTE"),
    ("MANCANTE", ["MISSING", "MISSING", "MISSING"], "MANCANTE"),
    ("MANCANTE", ["FOUND", "MISSING", "MISSING"], "PARZIALE"),
    ("MANCANTE", ["FOUND", "FOUND", "FOUND"], "NON_DETERMINABILE"),
    ("NON_DETERMINABILE", ["FOUND", "FOUND", "FOUND"], "NON_DETERMINABILE"),  # never promoted
    ("NON_APPLICABILE", ["MISSING", "MISSING", "MISSING"], "NON_APPLICABILE"),
])
def test_decision_table(llm, cov, expected):
    elements = [el(c["name"], s, supported=s != "MISSING") for c, s in zip(CATALOG, cov, strict=True)]
    r = run(llm, elements)
    assert r.status == expected
    assert (expected != llm) == ("status_corrected" in r.caps)


def test_without_catalog_the_model_elements_are_required_and_none_means_not_determinable():
    r = run("PARZIALE", [el("A", "FOUND"), el("B", "MISSING", False)], catalog=[], source="none")
    assert r.status == "PARZIALE" and r.confidence == 0.6  # elements derived by the model
    assert run("CONFORME", [], catalog=[], source="none").status == "NON_DETERMINABILE"


def test_confidence_is_capped_by_weak_evidence_unvalidated_elements_and_output_issues():
    ok = [el("Responsabile", "FOUND"), el("Periodicità", "FOUND"), el("Evidenza", "FOUND")]
    assert run("CONFORME", ok, weak=True).confidence == 0.5
    assert run("CONFORME", ok, source="draft").confidence == 0.75
    assert run("CONFORME", ok, issues=["citation_not_found"]).confidence == 0.6
    assert run("CONFORME", ok, confidence=0.3, weak=True).confidence == 0.3  # a cap never raises confidence


def test_non_applicable_always_needs_confirmation():
    r = run("NON_APPLICABILE", [])
    assert r.status == "NON_APPLICABILE" and r.review_reasons


def test_element_coverage_mapping():
    assert element_coverage(el("x", "FOUND")) == "COVERED"
    assert element_coverage(el("x", "PARTIAL")) == "PARTIAL"
    assert element_coverage(el("x", "PARTIAL", supported=False)) == "UNVERIFIED"
    assert element_coverage(el("x", "MISSING")) == "MISSING"


def test_out_of_scope_model_elements_are_not_required():
    elements = [el("A", "FOUND"), {**el("Da altra misura", "MISSING", False), "in_scope": False}]
    r = run("PARZIALE", elements, catalog=[], source="none")
    assert r.engine_status == "CONFORME" and [x["name"] for x in r.elements] == ["A"]
    assert r.status == "PARZIALE"  # the model's more prudent verdict is kept


def test_when_no_element_is_anchored_all_model_elements_are_kept():
    elements = [{**el("Approvazione del piano", "MISSING", False), "in_scope": False}]
    r = run("MANCANTE", elements, catalog=[], source="none")
    assert r.engine_status == "MANCANTE" and r.status == "MANCANTE"  # never NON_DETERMINABILE for this
