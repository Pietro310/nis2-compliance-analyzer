import json

import pytest
from pydantic import BaseModel

from app.services.llm.base import ChatMessage
from app.services.llm.structured import StructuredOutputError, run_structured
from app.services.requirements.elements import is_grounded
from tests.fakes import FakeLLM

SOURCE = ("I ruoli e le responsabilità di cui al punto 1 sono riesaminati e, se opportuno, aggiornati "
          "periodicamente e comunque almeno ogni due anni, nonché qualora si verifichino incidenti significativi, "
          "variazioni organizzative o mutamenti dell’esposizione alle minacce.")


@pytest.mark.parametrize("quote,expected", [
    ("almeno ogni due anni", True),
    ("ALMENO OGNI DUE ANNI", True),  # case
    ("mutamenti dell'esposizione alle minacce", True),  # ' vs ’
    ("I ruoli e le responsabilità ... almeno ogni due anni", True),  # ellipsis, in order
    ("almeno ogni due anni … I ruoli e le responsabilità", False),  # wrong order
    ("almeno ogni tre anni", False),  # invented frequency
    ("ogni", False),  # too short to ground anything
    ("", False),
])
def test_grounding(quote, expected):
    assert is_grounded(quote, SOURCE) is expected


class Answer(BaseModel):
    status: str
    score: int


def test_structured_output_valid_first_time():
    llm = FakeLLM([json.dumps({"status": "ok", "score": 3})])
    res = run_structured(llm, [ChatMessage("user", "x")], Answer)
    assert res.value.score == 3 and res.attempts == 1 and not res.repaired


def test_structured_output_single_repair():
    llm = FakeLLM(["non è json", json.dumps({"status": "ok", "score": 1})])
    res = run_structured(llm, [ChatMessage("user", "x")], Answer)
    assert res.repaired and res.attempts == 2 and res.errors
    repair_msg = llm.calls[1][-1].content
    assert "schema JSON" in repair_msg  # the model is told what was wrong
    assert llm.calls[1][-2].role == "assistant"  # and sees its own invalid answer


def test_structured_output_fails_after_one_repair():
    llm = FakeLLM(["{}", json.dumps({"status": "ok"})])  # missing fields twice
    with pytest.raises(StructuredOutputError) as exc:
        run_structured(llm, [ChatMessage("user", "x")], Answer)
    assert len(llm.calls) == 2  # exactly one repair attempt, never more
    assert exc.value.details["errors"]
