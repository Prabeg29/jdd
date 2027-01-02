"""A synthetic verdict, shared by the unit and integration tests."""

from copy import deepcopy
from typing import Any

NOT_STATED = {"status": "not_stated", "quote": ""}
VERDICT: dict[str, Any] = {
    "constraints": {
        "location": {"status": "met", "quote": "Sydney"},
        "work_rights": NOT_STATED,
        "experience": NOT_STATED,
        "salary": NOT_STATED,
    },
    "role": {"level": "strong", "evidence": "Builds services"},
    "skills": {
        "level": "strong",
        "matched_must_haves": ["LangA"],
        "missing_must_haves": [],
        "evidence": "LangA",
    },
    "seniority": {"level": "match", "evidence": "Mid level"},
    "preference": {"level": "strong", "evidence": "Hybrid"},
    "red_flags": [],
    "strengths": ["Fits"],
    "gaps": [],
    "summary": "A good fit",
    "attributes": {},
}


def verdict(**overrides: Any) -> dict[str, Any]:
    """The verdict with whole top-level fields or single constraints replaced"""
    result = deepcopy(VERDICT)
    for name, value in overrides.items():
        (result["constraints"] if name in result["constraints"] else result)[name] = value
    return result
