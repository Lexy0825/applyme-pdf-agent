"""Section headings and sidebar contacts of the CV parser."""

from __future__ import annotations

import pytest

from app.extract import _basics, _contact_details, _languages, _section_key, _split_keywords


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Su di me", "summary"),
        ("Esperienze -Formazione extra", "work"),
        ("Esperienze-Formazioneextra", "work"),
        ("Contatti", "contacts"),
        ("ISTRUZIONE", "education"),
        ("Esperienza: sviluppo siti web", None),
    ],
)
def test_section_headings(line: str, expected: str | None) -> None:
    assert _section_key(line) == expected


def test_contacts_section_fills_basics() -> None:
    basics = {
        "name": "Leonardo Collaretta",
        "headline": None,
        "email": None,
        "phone": None,
        "location": None,
        "links": [],
    }
    provenance: list[dict] = []

    _contact_details(
        [
            (1, "+39 339 508 8422"),
            (1, "leo.market.it@gmail.com"),
            (1, "Corso L.A Martinetti 117, Genova"),
            (1, "https://github.com/leonardo"),
        ],
        basics,
        provenance,
    )

    assert basics["email"] == "leo.market.it@gmail.com"
    assert basics["phone"]
    assert basics["location"] == "Corso L.A Martinetti 117, Genova"
    assert basics["links"] == ["https://github.com/leonardo"]
    assert {item["field"] for item in provenance} >= {
        "basics.email",
        "basics.phone",
        "basics.location",
        "basics.links",
    }


def test_contact_line_splits_headline_from_city() -> None:
    """Titolo, recapiti e città sulla stessa riga: ognuno al suo campo."""
    provenance: list[dict] = []

    basics = _basics(
        [
            (1, "Giulia Ferrari"),
            (
                1,
                "Product Designer \u00b7 7 anni \u00b7 giulia.ferrari@example.com \u00b7 "
                "+39 340 123 4567 \u00b7 Milano, Italia",
            ),
            (1, "linkedin.com/in/giuliaferrari"),
        ],
        provenance,
        [],
    )

    assert basics["name"] == "Giulia Ferrari"
    assert basics["email"] == "giulia.ferrari@example.com"
    assert basics["phone"] == "+39 340 123 4567"
    assert basics["headline"] == "Product Designer \u00b7 7 anni", "la città non è parte del titolo"
    assert basics["location"] == "Milano, Italia"
    assert basics["links"] == ["linkedin.com/in/giuliaferrari"]
    assert {item["field"] for item in provenance} >= {
        "basics.headline",
        "basics.location",
        "basics.email",
        "basics.phone",
    }


def test_contact_line_without_city_keeps_the_whole_headline() -> None:
    basics = _basics(
        [(1, "Mario Rossi"), (1, "Backend Engineer \u00b7 mario@example.com")],
        [],
        [],
    )

    assert basics["headline"] == "Backend Engineer"
    assert basics["location"] is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("A/B test, UI/UX, Figma", ["A/B test", "UI/UX", "Figma"]),
        ("Figma | Design system | Prototipi", ["Figma", "Design system", "Prototipi"]),
    ],
)
def test_skills_keep_slash_pairs(value: str, expected: list[str]) -> None:
    assert _split_keywords(value) == expected


def test_languages_skip_narrative_and_merge_duplicates() -> None:
    entries = _languages(
        [
            (2, "IngleseUsA/uK"),
            (2, "Inglese - Appreso principalmente a scuola,"),
            (2, "Italiano L1"),
            (2, "Tedesco Al"),
            (2, "da autodidatta attraverso la fine del 2025"),
        ],
        [],
    )

    assert entries == [
        {"language": "Inglese", "level": None},
        {"language": "Italiano", "level": "L1"},
        {"language": "Tedesco", "level": "A1"},
    ]
