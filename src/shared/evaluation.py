"""What an evaluation costs, and how its verdict is checked against the job."""

from typing import Any

from anthropic.types import Usage

from shared.schemas.jobs import JobAttributes
from shared.schemas.verdict import Verdict
from shared.settings.pipeline import Prices

# Both on the high side, so the estimate normally exceeds the actual cost.
CHARS_PER_TOKEN = 3.5
OUTPUT_TOKENS = 3000


def estimate_cost(shared_chars: int, message: str, prices: Prices) -> float:
    """A request's cost in USD before it is sent, assuming it finds nothing in the cache"""
    return (
        shared_chars / CHARS_PER_TOKEN * prices.cache_write
        + len(message) / CHARS_PER_TOKEN * prices.input
        + OUTPUT_TOKENS * prices.output
    ) / 1_000_000


def actual_cost(usage: Usage, prices: Prices) -> float:
    """What a finished request cost in USD"""
    return (
        usage.input_tokens * prices.input
        + (usage.cache_creation_input_tokens or 0) * prices.cache_write
        + (usage.cache_read_input_tokens or 0) * prices.cache_read
        + usage.output_tokens * prices.output
    ) / 1_000_000


def drop_unquoted_violations(verdict: Verdict, posting: str) -> tuple[Verdict, list[str]]:
    """Turn each violation whose quote isn't in the posting into not_stated, and name them"""
    text = "".join(posting.casefold().split())
    invented = []
    for name, constraint in verdict.constraints:
        quote = "".join(constraint.quote.casefold().split())
        if constraint.status == "violated" and (not quote or quote not in text):
            invented.append(name)
    not_stated = {"status": "not_stated", "quote": ""}
    content = verdict.model_dump()
    content["constraints"] |= {name: not_stated for name in invented}
    return Verdict.model_validate(content), invented


def add_attributes(stored: dict[str, Any], extracted: JobAttributes) -> dict[str, Any]:
    """The job's attributes plus the extracted ones it lacks, marked as from the LLM"""
    found = extracted.model_dump(exclude_none=True)
    if "salary" in found and not {"min", "max"} & found["salary"].keys():
        del found["salary"]
    return {
        name: attribute | {"source": "llm"}
        for name, attribute in found.items()
        if attribute.get("value", True) not in ("", [])
    } | stored
