import pytest

from shared.integrations.ats.normalize import (
    content_hash,
    html_to_text,
    normalize_title,
    parse_address,
    parse_locations,
)


def test_html_to_text_keeps_paragraphs_and_list_items() -> None:
    markup = (
        "<div><p>About <strong>us</strong>&nbsp;&amp; you</p>\n<p>You will:</p>"
        "<ul>\n<li>Build</li>\n<li><p>Run <em>it</em></p></li></ul><p>Line<br>break</p></div>"
    )
    assert html_to_text(markup) == ("About us & you\n\nYou will:\n- Build\n- Run it\n\nLine\nbreak")


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("  Sr. Software Engineer (Backend) ", "sr software engineer backend"),
        ("C++ / C# Developer", "c++ c# developer"),
    ],
)
def test_normalize_title(title: str, expected: str) -> None:
    assert normalize_title(title) == expected


SYDNEY = {"city": "Sydney", "region": "NSW", "country": "AU"}
MELBOURNE = {"city": "Melbourne", "region": "VIC", "country": "AU"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sydney, NSW", [SYDNEY]),
        ("SYDNEY, Australia", [SYDNEY]),
        ("Perth, WA", [{"city": "Perth", "region": "WA", "country": "AU"}]),
        ("Auckland, NZ", [{"city": "Auckland", "country": "NZ"}]),
        ("Melbourne or Sydney", [MELBOURNE, SYDNEY]),
        ("Sydney, Melbourne", [SYDNEY, MELBOURNE]),
        ("Sydney, London, UK", [SYDNEY, {"country": "GB"}]),
        ("Remote - Australia", [{"country": "AU", "remote": True}]),
        ("Remote, US", [{"country": "US", "remote": True}]),
        ("Queensland", [{"region": "QLD", "country": "AU"}]),
        ("Remote", [{"remote": True}]),
        # Not the Australian places of the same name.
        ("Melbourne, FL", [{}]),
        ("Melbourne, Florida", [{"country": "US"}]),
        ("Victoria, BC", [{}]),
        ("Seattle, WA", [{}]),
        ("Somewhere nice", [{}]),
        ("", []),
    ],
)
def test_parse_locations(text: str, expected: list[dict]) -> None:
    locations = parse_locations(text)
    assert all(location["text"] for location in locations)
    assert [{k: v for k, v in loc.items() if k != "text"} for loc in locations] == expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        (("Sydney HQ", "Sydney", "New South Wales", "Australia"), SYDNEY),
        (("Sydney", "Sydney", "Australia", "Australia"), SYDNEY),
        (("Sydney", None, None, "Australia"), SYDNEY),
        (("Sydney", None, None, None), SYDNEY),
        (
            ("Cairns", "Cairns", "Queensland", "Australia"),
            {"city": "Cairns", "region": "QLD", "country": "AU"},
        ),
        (
            ("Melbourne", "Melbourne", "Florida", "USA"),
            {"city": "Melbourne", "region": "Florida", "country": "US"},
        ),
        (("Remote (US)", "", "", "United States"), {"country": "US", "remote": True}),
        (("Spain", "Spain", "Spain", "Spain"), {"country": "ES"}),
        (("Europe", None, None, "European Union"), {}),
    ],
)
def test_parse_address(address: tuple[str | None, ...], expected: dict) -> None:
    assert parse_address(*address) == [{"text": address[0]} | expected]


def fingerprint(markup: str = "<p>One</p><p>Two</p>", **overrides: object) -> str:
    job = {
        "title_norm": "engineer",
        "locations": [{"text": "Sydney"}, {"text": "Perth"}],
        "attributes": {},
        "description_text": html_to_text(markup),
    }
    return content_hash(job | overrides)


def test_content_hash_ignores_markup_whitespace_and_location_order() -> None:
    assert fingerprint("<ul><li>One</li>\n\n<li>Two</li></ul>") == fingerprint()
    assert fingerprint(locations=[{"text": "Perth"}, {"text": "Sydney"}]) == fingerprint()


def test_content_hash_changes_with_content() -> None:
    salary = {"salary": {"min": 1, "source": "ats"}}
    hashes = {
        fingerprint(),
        fingerprint("<p>One</p><p>Three</p>"),
        fingerprint(title_norm="manager"),
        fingerprint(locations=[{"text": "Sydney"}]),
        fingerprint(attributes=salary),
    }
    assert len(hashes) == 5
