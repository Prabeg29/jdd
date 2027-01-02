"""Turn a verdict into a score. Plain code, so the same verdict always scores the same."""

from shared.schemas.verdict import Verdict
from shared.settings.pipeline import ScoringConfig


def score_verdict(verdict: Verdict, scoring: ScoringConfig) -> tuple[float, bool]:
    """The score from 0 to 100, and whether the job is a match"""
    fit = sum(
        getattr(scoring.weights, name) * getattr(scoring.levels, getattr(verdict, name).level)
        for name in ("role", "skills", "seniority", "preference")
    )
    penalty = min(len(verdict.red_flags) * scoring.red_flag_penalty, scoring.red_flag_max_penalty)
    score = round(max(fit - penalty, 0), 1)
    violated = any(constraint.status == "violated" for _, constraint in verdict.constraints)
    return score, not violated and score >= scoring.threshold
