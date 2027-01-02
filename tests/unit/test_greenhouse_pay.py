"""Greenhouse's per-posting pay ranges."""

from typing import Any

import pytest

from shared.integrations.ats.greenhouse import parse_pay


def pay_range(low: int | None, high: int | None, currency: str = "AUD") -> dict[str, Any]:
    return {"min_cents": low, "max_cents": high, "currency_type": currency, "title": "Pay"}


@pytest.mark.parametrize(
    ("ranges", "expected"),
    [
        ([pay_range(9000000, 11000000)], (90000, 110000)),
        ([pay_range(9000000, 11000000), pay_range(8000000, 12000000)], (80000, 120000)),
        ([pay_range(9000000, 11000000), pay_range(100, 99000000, "USD")], (90000, 110000)),
        ([pay_range(5000, 8000)], None),  # 50-80 can only be hourly
        ([pay_range(None, None)], None),
        ([], None),
    ],
)
def test_parse_pay(ranges: list[dict[str, Any]], expected: tuple[float, float] | None) -> None:
    salary = parse_pay(ranges)
    assert (salary and (salary.min, salary.max)) == expected
