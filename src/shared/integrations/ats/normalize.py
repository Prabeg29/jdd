"""Turn ATS text into the forms stored on ``jobs``."""

import hashlib
import json
import re
from html.parser import HTMLParser
from typing import Any

from shared.schemas.jobs import Location

BLOCK_TAGS = {"p", "div", "ul", "ol", "table", "tr", "hr", "h1", "h2", "h3", "h4", "h5", "h6"}

# name: (city, region, country)
CITIES = {
    "sydney": ("Sydney", "NSW", "AU"),
    "newcastle": ("Newcastle", "NSW", "AU"),
    "wollongong": ("Wollongong", "NSW", "AU"),
    "melbourne": ("Melbourne", "VIC", "AU"),
    "geelong": ("Geelong", "VIC", "AU"),
    "brisbane": ("Brisbane", "QLD", "AU"),
    "gold coast": ("Gold Coast", "QLD", "AU"),
    "sunshine coast": ("Sunshine Coast", "QLD", "AU"),
    "perth": ("Perth", "WA", "AU"),
    "adelaide": ("Adelaide", "SA", "AU"),
    "canberra": ("Canberra", "ACT", "AU"),
    "hobart": ("Hobart", "TAS", "AU"),
    "darwin": ("Darwin", "NT", "AU"),
    "auckland": ("Auckland", None, "NZ"),
    "wellington": ("Wellington", None, "NZ"),
    "christchurch": ("Christchurch", None, "NZ"),
    "hamilton": ("Hamilton", None, "NZ"),
    "dunedin": ("Dunedin", None, "NZ"),
}
# WA, SA and NT are left out: alone they are ambiguous ("Seattle, WA").
REGIONS = {
    "nsw": "NSW",
    "new south wales": "NSW",
    "vic": "VIC",
    "victoria": "VIC",
    "qld": "QLD",
    "queensland": "QLD",
    "western australia": "WA",
    "south australia": "SA",
    "tas": "TAS",
    "tasmania": "TAS",
    "northern territory": "NT",
}
COUNTRIES = {
    "australia": "AU",
    "au": "AU",
    "new zealand": "NZ",
    "nz": "NZ",
    "united states": "US",
    "usa": "US",
    "us": "US",
    "florida": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "england": "GB",
    "scotland": "GB",
    "canada": "CA",
    "ireland": "IE",
    "india": "IN",
    "singapore": "SG",
}
FOREIGN = "|".join(name for name, code in COUNTRIES.items() if code not in ("AU", "NZ"))
# "Melbourne, FL" and "Perth, Scotland" are not the Australian cities.
ELSEWHERE = rf"(?!\s*,\s*(?:(?!(?i:wa|sa|nt|au|nz)\b)[A-Z]{{2}}\b|(?i:{FOREIGN})\b))"


class TextExtractor(HTMLParser):
    """Collects text, with line breaks where the markup has blocks and list items."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "li":
            self.parts.append("\n- ")
        elif tag == "br":
            self.parts.append("\n")
        elif tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(re.sub(r"\s+", " ", data))


def html_to_text(markup: str) -> str:
    """Readable plain text that keeps paragraph breaks and list items"""
    extractor = TextExtractor()
    extractor.feed(markup)
    extractor.close()
    text = re.sub(r" *\n *", "\n", "".join(extractor.parts))
    text = re.sub(r"\n+-\s+", "\n- ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return re.sub(r" {2,}", " ", text).strip()


def normalize_title(title: str) -> str:
    """Lowercase words only, keeping + and # so C, C++ and C# stay different"""
    return re.sub(r"[^\w+#]+", " ", title.casefold()).strip()


def find_names(names: dict[str, Any], text: str) -> list[Any]:
    """The values whose name appears in the text as whole words"""
    return [v for name, v in names.items() if re.search(rf"\b(?i:{name})\b{ELSEWHERE}", text)]


def parse_locations(text: str) -> list[dict[str, Any]]:
    """Every place named in an ATS location; an unrecognized one keeps only its text"""
    locations = []
    for part in re.split(r"[;|\n]|\bor\b", text):
        part = part.strip()
        if not part:
            continue
        places = find_names(CITIES, part)
        found_regions = {region for _, region, _ in places}
        places += [
            (None, region, "AU")
            for region in dict.fromkeys(find_names(REGIONS, part))
            if region not in found_regions
        ]
        found_countries = {country for _, _, country in places}
        places += [
            (None, None, country)
            for country in dict.fromkeys(find_names(COUNTRIES, part))
            if country not in found_countries
        ]
        remote = True if re.search(r"\bremote\b", part, re.IGNORECASE) else None
        for city, region, country in places or [(None, None, None)]:
            location = Location(text=part, city=city, region=region, country=country, remote=remote)
            locations.append(location.model_dump(exclude_none=True))
    return locations


def content_hash(job: dict[str, Any]) -> str:
    """Fingerprint of what a candidate would read, ignoring markup and whitespace"""
    description = re.sub(r"^- ", "", job["description_text"], flags=re.MULTILINE)
    content = {
        "title": job["title_norm"],
        "locations": sorted(json.dumps(loc, sort_keys=True) for loc in job["locations"]),
        "attributes": job["attributes"],
        "description": "".join(description.split()),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
