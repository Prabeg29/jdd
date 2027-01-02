"""Apply the rules of ``screening.yaml`` to one job. Any failing rule screens it out."""

import re
from datetime import UTC, datetime
from typing import Any

from shared.integrations.ats.normalize import REGIONS, normalize_title
from shared.schemas.companies import company_slug
from shared.schemas.jobs import JobAttributes, RuleResult, Salary, ScreeningResult
from shared.schemas.screening import (
    AcceptedPlace,
    ExperienceRules,
    LocationRules,
    SalaryRules,
    ScreeningRules,
    TitleRules,
    UnknownPolicy,
    WorkRightsRules,
)


def screen(
    slug: str,
    title: str,
    locations: list[dict[str, Any]],
    attributes: dict[str, Any],
    rules: ScreeningRules,
) -> ScreeningResult:
    """Run every configured rule, so the stored reasons are complete"""
    results = [blocked_company_rule(slug, rules.blocked_companies), title_rule(title, rules.title)]
    if rules.location:
        results.append(location_rule(locations, rules.location))
    if rules.salary:
        salary = JobAttributes.model_validate(attributes).salary
        results.append(salary_rule(salary, rules.salary))
    if rules.work_rights:
        results.append(work_rights_rule(rules.work_rights))
    if rules.experience:
        results.append(experience_rule(rules.experience))
    return ScreeningResult(
        outcome="screened_out" if any(r.outcome == "fail" for r in results) else "candidate",
        rules=results,
        ruleset_version=rules.version,
        screened_at=datetime.now(UTC),
    )


def blocked_company_rule(slug: str, blocked: list[str]) -> RuleResult:
    """Fail when the company's normalized name is on the block list"""
    if slug in {company_slug(name) for name in blocked}:
        return RuleResult(rule="blocked_company", outcome="fail", detail="blocked company")
    return RuleResult(rule="blocked_company", outcome="pass", detail="not blocked")


def title_rule(title: str, rules: TitleRules) -> RuleResult:
    """Match the phrases as whole words; avoid beats allow"""
    # Normalized text separates words with one space, so padding makes `in` match whole words.
    padded = f" {expand(title, rules.abbreviations)} "
    for phrase in rules.avoid:
        if f" {expand(phrase, rules.abbreviations)} " in padded:
            detail = f"matched avoid phrase '{phrase}'"
            return RuleResult(rule="title", outcome="fail", detail=detail)
    for phrase in rules.allow:
        if f" {expand(phrase, rules.abbreviations)} " in padded:
            detail = f"matched allow phrase '{phrase}'"
            return RuleResult(rule="title", outcome="pass", detail=detail)
    return RuleResult(rule="title", outcome="fail", detail="matched no allow phrase")


def expand(text: str, abbreviations: dict[str, str]) -> str:
    """Normalize a title or phrase and write its abbreviations out"""
    names = {normalize_title(k): normalize_title(v) for k, v in abbreviations.items()}
    names.pop("", None)
    text = normalize_title(text)
    if not names:
        return text
    longest_first = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.sub(rf"(?<!\S)(?:{longest_first})(?!\S)", lambda m: names[m[0]], text)


def location_rule(locations: list[dict[str, Any]], rules: LocationRules) -> RuleResult:
    """Pass when any location is accepted, fail when every known one is outside"""
    known = [location for location in locations if location.get("country")]
    undecided = not known
    for location in known:
        if location.get("remote") and location["country"] in rules.accept_remote:
            detail = f"remote within {location['country']}"
            return RuleResult(rule="location", outcome="pass", detail=detail)
        matches = [matches_place(location, place) for place in rules.accept]
        if True in matches:
            detail = f"accepted location '{location['text']}'"
            return RuleResult(rule="location", outcome="pass", detail=detail)
        undecided = undecided or None in matches
    if undecided:
        places = [", ".join(filter(None, (p.city, p.region, p.country))) for p in rules.accept] + [
            f"remote within {country}" for country in rules.accept_remote
        ]
        # The judge decides it from the posting text, so it needs the setting.
        detail = f"location not stated precisely enough, accepted: {'; '.join(places)}"
        return unknown("location", detail, rules.unknown)
    names = ", ".join(dict.fromkeys(location["text"] for location in known))
    return RuleResult(rule="location", outcome="fail", detail=f"outside accepted places: {names}")


def matches_place(location: dict[str, Any], place: AcceptedPlace) -> bool | None:
    """None when the location is too broad to tell, e.g. "Australia" against one city"""
    region = place.region and REGIONS.get(place.region.casefold(), place.region)
    result: bool | None = True
    for accepted, stated in (
        (place.country, location["country"]),
        (region, location.get("region")),
        (place.city, location.get("city")),
    ):
        if accepted is None:
            continue
        if stated is None:
            result = None
        elif stated.casefold() != accepted.casefold():
            return False
    return result


def salary_rule(salary: Salary | None, rules: SalaryRules) -> RuleResult:
    """Compare the top of the ATS-supplied annual pay with the minimum"""
    # The judge decides an unknown from the posting text, so it needs the setting.
    minimum = f"minimum {rules.min_annual} {rules.currency} per year"
    if salary is None or salary.source != "ats":
        return unknown("salary", f"no salary from the ATS, {minimum}", rules.unknown)
    if salary.currency != rules.currency or salary.period != "year":
        detail = f"salary is in {salary.currency} per {salary.period}, {minimum}"
        return unknown("salary", detail, rules.unknown)
    top = salary.min if salary.max is None else salary.max
    if top is None:
        return unknown("salary", f"no salary from the ATS, {minimum}", rules.unknown)
    below = top < rules.min_annual
    return RuleResult(
        rule="salary",
        outcome="fail" if below else "pass",
        detail=f"{top:.0f} {salary.currency} is {'below' if below else 'at or above'} "
        f"the minimum {rules.min_annual}",
    )


def work_rights_rule(rules: WorkRightsRules) -> RuleResult:
    """Always unknown: the judge decides it from the posting text"""
    sponsorship = "needs" if rules.candidate.needs_sponsorship else "does not need"
    detail = f"candidate status '{rules.candidate.status}', {sponsorship} sponsorship"
    return unknown("work_rights", detail)


def experience_rule(rules: ExperienceRules) -> RuleResult:
    """Always unknown: the judge decides it from the posting text"""
    detail = f"candidate has {rules.candidate_years:g} years, tolerance {rules.tolerance:g}"
    return unknown("experience", detail)


def unknown(rule: str, detail: str, policy: UnknownPolicy = "keep") -> RuleResult:
    """An undecided rule, or a failed one where the rules say so"""
    if policy == "fail":
        return RuleResult(rule=rule, outcome="fail", detail=f"{detail} (unknown counts as fail)")
    return RuleResult(rule=rule, outcome="unknown", detail=detail)


def failed_checks(rules: ScreeningRules) -> list[str]:
    """The declared title checks that the title rule does not meet"""
    problems = []
    for expected, titles in (("pass", rules.checks.pass_), ("fail", rules.checks.fail)):
        for title in titles:
            result = title_rule(title, rules.title)
            if result.outcome != expected:
                problems.append(
                    f"checks.{expected}: '{title}' does not {expected}, {result.detail}"
                )
    return problems
