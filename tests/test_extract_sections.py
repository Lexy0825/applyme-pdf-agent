"""Section headings and sidebar contacts of the CV parser."""

from __future__ import annotations

import pytest

from app.extract import _contact_details, _languages, _section_key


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
