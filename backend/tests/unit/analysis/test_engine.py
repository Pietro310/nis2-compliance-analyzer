"""Requirements Engine (spec §29): deterministic, documented, testable status logic."""

from __future__ import annotations

from datetime import date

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


# ------------------------------------------------------------------ engine v2: scope, relation, checks
def v2(llm_status, elements, **kw):
    return evaluate(llm_status=llm_status, llm_confidence=0.9, model_elements=elements, catalog_elements=[],
                    elements_source="validated", company_citations=kw.pop("citations", 1), weak_evidence=False,
                    output_issue_types=[], **kw)


def test_relation_is_primary_only_when_the_catalog_assigns_the_requirement():
    assert v2("PARZIALE", [el("A", "PARTIAL")], relation="PRIMARIO").relation == "SECONDARIO"
    assert v2("PARZIALE", [el("A", "PARTIAL")], relation="FUORI_AMBITO", catalog_listed=True).relation == "PRIMARIO"


def test_document_analysis_never_concludes_missing_for_another_documents_requirement():
    docs = [{"code": "HR-02", "title": "Nomine degli amministratori di sistema"}]
    for rel in ("FUORI_AMBITO", "CORRELATO"):
        r = v2("MANCANTE", [el("Nomina", "MISSING", False)], relation=rel, expected_documents=docs)
        assert r.status == "NON_DETERMINABILE" and r.drop_suggested_text
        assert r.catalog_action == "Verificare/creare/aggiornare il documento previsto dal catalogo: " \
                                   "HR-02 – Nomine degli amministratori di sistema."
        assert r.cause and r.review_reasons
    # a primary/secondary document can be MANCANTE
    assert v2("MANCANTE", [el("X", "MISSING", False)], relation="SECONDARIO").status == "MANCANTE"


def test_corpus_analysis_missing_only_if_the_expected_document_was_uploaded():
    docs = [{"code": "RIS-02", "title": "Valutazione del rischio"}]
    r = v2("MANCANTE", [el("X", "MISSING", False)], relation="FUORI_AMBITO", mode="CORPUS_ANALYSIS",
           expected_documents=docs, corpus_codes={"GOV-05"})
    assert r.status == "NON_DETERMINABILE" and "RIS-02" in r.catalog_action
    r = v2("MANCANTE", [el("X", "MISSING", False)], relation="FUORI_AMBITO", mode="CORPUS_ANALYSIS",
           expected_documents=docs, corpus_codes={"RIS-02"})
    assert r.status == "MANCANTE"


def test_expired_review_prevents_compliance_and_outdated_is_not_missing():
    r = v2("CONFORME", [el("Elenco", "FOUND")], requirement_temporal=True, temporal_problem=True,
           temporal_reasons=["riesame scaduto"])
    assert r.status == "PARZIALE" and "temporal_problem" in r.caps
    r = v2("MANCANTE", [el("Elenco aggiornato", "MISSING", False)], catalog_listed=True, temporal_problem=True,
           requirement_temporal=True)
    assert r.status == "PARZIALE" and any("non risulta aggiornato" in x for x in r.rules)
    # without a validity problem a primary document without the evidence stays MANCANTE
    assert v2("MANCANTE", [el("X", "MISSING", False)], catalog_listed=True).status == "MANCANTE"


def test_same_action_on_another_object_is_not_evidence():
    e = {**el("Riesame dei ruoli", "FOUND"), "object_match": False, "evidence_object": "inventario"}
    r = v2("CONFORME", [e])
    assert r.status == "MANCANTE" and r.coverage == {"OBJECT_MISMATCH": 1}


def test_declarations_and_ambiguous_tables_are_not_full_proof():
    decl = {**el("Approvazione", "FOUND"), "evidence_kinds": ["dichiarazione"]}
    assert v2("CONFORME", [decl]).status == "PARZIALE"
    amb = {**el("Elenco", "FOUND"), "ambiguous_only": True}
    r = v2("CONFORME", [amb], ambiguous_evidence=True)
    assert r.status == "PARZIALE" and "ambiguous_table" in r.caps


def test_acknowledgement_is_not_approval_and_competence_matters():
    ok = [el("Contenuti del piano", "FOUND")]
    presa = v2("CONFORME", ok, approval={"required": True, "act": "presa_d_atto", "approver": "CdA",
                                         "competent": True})
    assert presa.status == "PARZIALE" and "presa d atto" in presa.approval["reason"]
    wrong = v2("CONFORME", ok, approval={"required": True, "act": "approvazione", "approver": "Responsabile IT",
                                         "competent": False})
    assert wrong.status == "PARZIALE" and "non competente" in wrong.approval["reason"]
    future = v2("CONFORME", ok, analysis_date=date(2026, 9, 30),
                approval={"required": True, "act": "delibera", "competent": True, "date": "15/03/2027"})
    assert future.status == "PARZIALE" and "futura" in future.approval["reason"]
    good = v2("CONFORME", ok, approval={"required": True, "act": "delibera", "competent": True})
    assert good.status == "CONFORME" and good.approval["coverage"] == "COVERED"
    unknown = v2("CONFORME", ok, approval={"required": True, "act": "approvazione", "competent": None})
    assert unknown.status == "PARZIALE"  # one element covered, the approval not determinable


def test_confidence_label_and_mandatory_review():
    r = v2("CONFORME", [el("A", "FOUND")])
    assert r.confidence_label == "alta" and not r.review_reasons
    r = v2("CONFORME", [el("A", "FOUND")], borderline_classification=True)
    assert r.confidence_label == "media" and r.review_reasons
    r = v2("MANCANTE", [el("A", "MISSING", False)], relation="CORRELATO")
    assert r.confidence_label in ("media", "bassa") and r.review_reasons


def test_a_declaration_proves_a_written_rule_but_not_an_approval():
    rule = {**el("Principio del minimo privilegio", "FOUND"), "evidence_kinds": ["dichiarazione"]}
    assert v2("CONFORME", [rule]).status == "CONFORME"
    appr = {**el("Approvazione del piano", "FOUND"), "evidence_kinds": ["dichiarazione"]}
    assert v2("CONFORME", [appr]).status == "PARZIALE"


def test_object_mismatch_counts_only_when_confirmed():
    flagged = {**el("Riesame dei ruoli", "FOUND"), "object_match": False}
    assert v2("CONFORME", [{**flagged, "mismatch_confirmed": True}]).status == "MANCANTE"
    assert v2("CONFORME", [{**flagged, "mismatch_confirmed": False}]).status == "CONFORME"


def test_declared_exclusions_prevent_compliance_of_a_completeness_requirement():
    r = v2("CONFORME", [el("Elenco", "FOUND")],
           scope_limitations=["Altri sistemi possono essere resi accessibili senza ulteriore registrazione."])
    assert r.status == "PARZIALE" and any("limitazioni" in x for x in r.rules) and r.review_reasons
    assert v2("CONFORME", [el("Elenco", "FOUND")], scope_limitations=[]).status == "CONFORME"
