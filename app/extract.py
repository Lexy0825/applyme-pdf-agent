"""Deterministic CV extraction with provenance.

No LLM is involved: the text layer is read with pdfplumber, cut into sections by
heading, and filled into the normalised schema with documented heuristics.
Every produced value records the page and the heuristic behind it, and the
original wording is always kept in ``text`` so nothing is silently dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

import pdfplumber

from app import errors
from app.columns import detect_span_columns
from app.config import Settings
from app.ocr import ocr_available, ocr_pdf_pages
from app.schema import CvDocument

HEADERS: dict[str, frozenset[str]] = {
    "summary": frozenset(
        {
            "profilo",
            "profilo professionale",
            "profilo personale",
            "sommario",
            "obiettivo",
            "chi sono",
            "su di me",
            "summary",
            "about",
            "about me",
            "professional summary",
        }
    ),
    "work": frozenset(
        {
            "esperienza",
            "esperienze",
            "esperienza professionale",
            "esperienze professionali",
            "esperienza lavorativa",
            "esperienze lavorative",
            "esperienze formazione extra",
            "esperienze e formazione",
            "esperienze formazione",
            "esperienze e formazione extra",
            "work experience",
            "experience",
            "professional experience",
            "employment",
        }
    ),
    "education": frozenset(
        {
            "istruzione",
            "istruzione e formazione",
            "formazione",
            "studi",
            "titoli di studio",
            "education",
            "education and training",
        }
    ),
    "skills": frozenset(
        {
            "competenze",
            "competenze tecniche",
            "competenze informatiche",
            "competenze trasversali",
            "capacità",
            "attitudini",
            "skills",
            "technical skills",
            "soft skills",
            "skill",
            "tecnologie",
        }
    ),
    "contacts": frozenset({"contatti", "recapiti", "contact", "contacts"}),
    "languages": frozenset({"lingue", "lingue parlate", "languages"}),
    "projects": frozenset({"progetti", "projects", "portfolio"}),
    "certifications": frozenset({"certificazioni", "certificati", "licenze", "certifications"}),
}

_FALLBACK_SECTIONS = ("projects", "certifications")
# Sections rendered in ``sections`` as free text; contacts are represented by
# the structured ``basics`` fields instead.
_SKIP_FALLBACK = frozenset({"contacts"})

BULLET_RE = re.compile(r"^\s*(?:[•·▪◦●*]|[-–—])\s*")
DATE_RANGE_RE = re.compile(
    r"((?:19|20)\d{2})\s*(?:[-–—]{1,2}|/|a|al|to|fino a)\s*"
    r"((?:19|20)\d{2}|presente|present|oggi|current|in corso|now)",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"(?:19|20)\d{2}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_CANDIDATE_RE = re.compile(r"\+?\(?\d[\d\s.\-()]{7,}\d")
LINK_RE = re.compile(
    r"(?:https?://|www\.)[^\s|,;]+|(?:linkedin\.com|github\.com|gitlab\.com)/[^\s|,;]+",
    re.IGNORECASE,
)

_SEPARATORS = (" — ", " – ", " - ", " | ", " @ ", " presso ", " at ")
_PRESENT_WORDS = frozenset({"presente", "present", "oggi", "current", "in corso", "now"})

Row = tuple[int, str]


@dataclass(slots=True)
class Extraction:
    document: dict[str, Any]
    provenance: list[dict[str, Any]]
    warnings: list[str]
    pages: int
    ocr_used: bool
    scanned_pages: list[int] = field(default_factory=list)


def _prov(field_name: str, page: int, section: str, confidence: float) -> dict[str, Any]:
    return {
        "source": "pdf:text",
        "method": "pdfplumber:text",
        "reference": f"p.{page} §{section}",
        "confidence": round(confidence, 2),
        "field": field_name,
    }


def _section_key(line: str) -> str | None:
    normalised = re.sub(r"\s+", " ", line.strip().rstrip(":")).lower()
    if not normalised or len(normalised) > 45:
        return None
    for key, titles in HEADERS.items():
        if normalised in titles:
            return key
    # OCR often glues a heading to the next word ("ESPERIENZE PROFESSIONALI"
    # read as "Esperienze-Formazioneextra"): accept a leading heading when the
    # suffix is short and separated by punctuation or a case change.
    compact = re.sub(r"[^a-zà-ÿ0-9]+", " ", normalised).strip()
    for key, titles in HEADERS.items():
        for title in titles:
            if len(title) < 6:
                continue
            if compact == title:
                return key
            if compact.startswith(title):
                remainder = compact[len(title) :].strip()
                # At most one glued word ("...-formazioneextra"), never a
                # sentence that merely starts with the section name.
                if remainder and len(remainder.split()) == 1 and len(remainder) <= 22:
                    return key
    return None


def _split_role_company(text: str) -> tuple[str, str | None]:
    for separator in _SEPARATORS:
        if separator in text:
            left, _, right = text.partition(separator)
            left = left.strip(" ,;·-")
            right = right.strip(" ,;·-")
            if left and right:
                return left, right
    return text.strip(" ,;·-"), None


def _normalise_end(value: str) -> str:
    return "present" if value.strip().lower() in _PRESENT_WORDS else value.strip()


def _find_phone(text: str) -> str | None:
    for candidate in PHONE_CANDIDATE_RE.findall(text):
        digits = re.sub(r"\D", "", candidate)
        if 8 <= len(digits) <= 15 and not YEAR_RE.fullmatch(candidate.strip()):
            return candidate.strip()
    return None


def _split_keywords(value: str) -> list[str]:
    # La barra non è un separatore: spezzerebbe "A/B test" e "UI/UX".
    parts = re.split(r"[,;|·•]|\s+-\s+", value)
    seen: list[str] = []
    for part in parts:
        cleaned = part.strip(" .-·")
        if len(cleaned) > 1 and cleaned not in seen:
            seen.append(cleaned)
    return seen


def _blank_work() -> dict[str, Any]:
    return {
        "role": None,
        "company": None,
        "location": None,
        "start": None,
        "end": None,
        "highlights": [],
    }


def _timeline(
    blocks: list[Row], *, prefix: str, section_title: str, provenance: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for page, raw in blocks:
        if BULLET_RE.match(raw):
            text = BULLET_RE.sub("", raw).strip()
            if not text:
                continue
            if not entries:
                entries.append(_blank_work())
            entries[-1]["highlights"].append(text)
            continue

        match = DATE_RANGE_RE.search(raw)
        if match:
            entry = _blank_work()
            entry["start"] = match.group(1)
            entry["end"] = _normalise_end(match.group(2))
            head = f"{raw[: match.start()]} {raw[match.end() :]}".strip(" ,;·-–—|")
            entry["role"], entry["company"] = _split_role_company(head)
            entries.append(entry)
            provenance.append(_prov(f"{prefix}[{len(entries) - 1}]", page, section_title, 0.55))
            continue

        if entries and not entries[-1]["role"]:
            entries[-1]["role"], entries[-1]["company"] = _split_role_company(raw)
            continue
        if entries and not entries[-1]["company"] and len(raw) < 90:
            entries[-1]["company"] = raw
            continue
        if entries and entries[-1]["company"] and len(raw) > 45:
            # Narrative continuation (OCR keeps sentences on their own line).
            entries[-1]["highlights"].append(raw)
            continue

        entry = _blank_work()
        entry["role"] = raw
        entries.append(entry)
        provenance.append(_prov(f"{prefix}[{len(entries) - 1}]", page, section_title, 0.4))

    return [entry for entry in entries if entry["role"] or entry["company"] or entry["highlights"]]


_SEGMENT_SPLIT = re.compile(r"[\u00b7|\u2022]")
_WHITESPACE = re.compile(r"\s+")
# Parole che segnalano una località: bastano per non confonderla col titolo.
_LOCATION_WORDS = (
    "italia",
    "italy",
    "deutschland",
    "germany",
    "spagna",
    "spain",
    "francia",
    "france",
    "svizzera",
    "switzerland",
)


def _looks_like_location(segment: str) -> bool:
    lowered = segment.lower()
    return "," in segment or any(word in lowered for word in _LOCATION_WORDS)


def _contact_segments(line: str, basics: dict[str, Any]) -> list[str]:
    """Segmenti di una riga di contatti, senza email, telefono e link.

    ``Titolo · Milano, Italia`` deve restare due cose distinte: la virgola
    della città non viene toccata.
    """
    text = line
    for value in (basics.get("email"), basics.get("phone")):
        if value:
            text = text.replace(str(value), " ")
    for link in basics.get("links") or []:
        text = text.replace(str(link), " ")

    segments: list[str] = []
    for raw in _SEGMENT_SPLIT.split(text):
        cleaned = _WHITESPACE.sub(" ", raw).strip(" -\u2013\u2014\u00b7|;")
        if cleaned:
            segments.append(cleaned)
    return segments


def _basics(
    header: list[Row], provenance: list[dict[str, Any]], warnings: list[str]
) -> dict[str, Any]:
    basics: dict[str, Any] = {
        "name": None,
        "headline": None,
        "email": None,
        "phone": None,
        "location": None,
        "links": [],
    }
    for page, line in header:
        if _section_key(line):
            # A heading left in the header (for example "Contatti") must not
            # become the name or the headline.
            continue
        # Un CV reale mette spesso titolo, email, telefono e città sulla stessa
        # riga separate da "·": ogni campo va letto, non solo il primo.
        email = EMAIL_RE.search(line)
        had_email = False
        if email:
            had_email = True
            if not basics["email"]:
                basics["email"] = email.group(0)
                provenance.append(_prov("basics.email", page, "header", 0.95))
        phone = _find_phone(line)
        had_phone = False
        if phone:
            had_phone = True
            if not basics["phone"]:
                basics["phone"] = phone
                provenance.append(_prov("basics.phone", page, "header", 0.85))
        links = LINK_RE.findall(line)
        had_link = False
        if links:
            had_link = True
            for link in links:
                if link not in basics["links"]:
                    basics["links"].append(link)
            provenance.append(_prov("basics.links", page, "header", 0.9))

        if had_email or had_phone or had_link:
            segments = _contact_segments(line, basics)
            headline_parts = [part for part in segments if not _looks_like_location(part)]
            locations = [part for part in segments if _looks_like_location(part)]
            if headline_parts and not basics["headline"]:
                basics["headline"] = " \u00b7 ".join(headline_parts)
                provenance.append(_prov("basics.headline", page, "header", 0.6))
            if locations and not basics["location"]:
                basics["location"] = locations[0]
                provenance.append(_prov("basics.location", page, "header", 0.5))
            continue

        if not basics["name"]:
            basics["name"] = line
            provenance.append(_prov("basics.name", page, "header", 0.75))
            continue
        # A sidebar often splits "Nome Cognome" on two lines.
        if (
            basics["name"].strip()
            and " " not in basics["name"].strip()
            and " " not in line.strip()
            and len(line.strip()) <= 30
            and line.strip().replace("'", "").replace("-", "").isalpha()
        ):
            basics["name"] = f"{basics['name'].strip()} {line.strip()}"
            continue
        if not basics["headline"]:
            basics["headline"] = line
            provenance.append(_prov("basics.headline", page, "header", 0.6))
            continue
        if not basics["location"] and ("," in line or "|" in line) and len(line) < 70:
            basics["location"] = line
            provenance.append(_prov("basics.location", page, "header", 0.5))

    if not basics["name"]:
        warnings.append("Intestazione non riconosciuta: il nome non è stato estratto.")
    return basics


def _contact_details(
    blocks: list[Row], basics: dict[str, Any], provenance: list[dict[str, Any]]
) -> None:
    """Fill phone/email/links/address from a sidebar "Contatti" section."""
    for page, line in blocks:
        if not basics["email"] and EMAIL_RE.search(line):
            basics["email"] = EMAIL_RE.search(line).group(0)  # type: ignore[union-attr]
            provenance.append(_prov("basics.email", page, "contacts", 0.95))
            continue
        if not basics["phone"] and _find_phone(line):
            basics["phone"] = _find_phone(line)
            provenance.append(_prov("basics.phone", page, "contacts", 0.85))
            continue
        if LINK_RE.search(line):
            for link in LINK_RE.findall(line):
                if link not in basics["links"]:
                    basics["links"].append(link)
            provenance.append(_prov("basics.links", page, "contacts", 0.9))
            continue
        if not basics["location"] and "," in line and len(line) < 70:
            basics["location"] = line.strip(" ,;·-")
            provenance.append(_prov("basics.location", page, "contacts", 0.5))


def _skills(blocks: list[Row], provenance: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for page, raw in blocks:
        text = BULLET_RE.sub("", raw).strip()
        if not text:
            continue
        label, separator, rest = text.partition(":")
        if separator:
            keywords = _split_keywords(rest)
            entry = {"label": label.strip() or None, "keywords": keywords}
        else:
            entry = {"label": None, "keywords": _split_keywords(text)}
        if not entry["keywords"] and not entry["label"]:
            continue
        groups.append(entry)
        provenance.append(_prov(f"skills[{len(groups) - 1}]", page, "skills", 0.5))
    return groups


LANGUAGE_NAMES = (
    "italiano",
    "inglese",
    "francese",
    "tedesco",
    "spagnolo",
    "portoghese",
    "olandese",
    "russo",
    "cinese",
    "giapponese",
    "coreano",
    "arabo",
    "turco",
    "greco",
    "polacco",
    "rumeno",
    "svedese",
    "norvegese",
    "danese",
    "finlandese",
    "ceco",
    "ucraino",
    "hindi",
    "latino",
)
_LEVEL_RE = re.compile(
    r"\b([A-C][12lI]|L[12]|madrelingua|nativo|native|fluente|intermedio|avanzato|base)\b",
    re.IGNORECASE,
)


def _language_name(text: str) -> str | None:
    compact = re.sub(r"[^a-zà-ÿ0-9]+", "", text.lower())
    for name in LANGUAGE_NAMES:
        if compact.startswith(name):
            return name.capitalize()
    return None


def _languages(blocks: list[Row], provenance: list[dict[str, Any]]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page, raw in blocks:
        text = BULLET_RE.sub("", raw).strip()
        if not text:
            continue
        name = _language_name(text)
        if not name:
            # Narrative lines after a language must not become languages.
            continue
        level_match = _LEVEL_RE.search(text)
        level = level_match.group(1) if level_match else None
        if level and re.fullmatch(r"[A-C][lI]", level):
            level = level[0] + "1"
        if level and re.fullmatch(r"[A-C][12]|L[12]", level):
            level = level.upper()
        if name in seen:
            continue
        seen.add(name)
        entries.append({"language": name, "level": level})
        provenance.append(_prov(f"languages[{len(entries) - 1}]", page, "languages", 0.6))
    return entries


def _page_lines(page: Any, columns: list[Any]) -> list[str]:
    lines: list[str] = []
    for column in columns:
        if len(columns) == 1:
            text = page.extract_text(x_tolerance=1.5, y_tolerance=3) or ""
        else:
            cropped = page.crop((column.x0, 0, column.x1, page.height))
            text = cropped.extract_text(x_tolerance=1.5, y_tolerance=3) or ""
        lines.extend(line.strip() for line in text.splitlines() if line.strip())
    return lines


def _read_rows(pdf_bytes: bytes) -> tuple[list[Row], list[str]]:
    rows: list[Row] = []
    page_texts: list[str] = []
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for index, page in enumerate(pdf.pages, start=1):
                words = page.extract_words(x_tolerance=1.2, y_tolerance=2) or []
                spans = [(float(word["x0"]), float(word["x1"])) for word in words]
                columns = detect_span_columns(spans, float(page.width or 0))
                lines = _page_lines(page, columns)
                text = "\n".join(lines)
                page_texts.append(text)
                rows.extend((index, line) for line in lines)
    except Exception as exc:  # noqa: BLE001 - pdfplumber raises many parser errors
        raise errors.bad_request("The PDF text layer could not be read.") from exc
    return rows, page_texts


def extract_cv(pdf_bytes: bytes, *, settings: Settings, language: str | None = None) -> Extraction:
    """Read ``pdf_bytes`` (already sanitised) and return the normalised CV."""
    rows, page_texts = _read_rows(pdf_bytes)
    pages = len(page_texts)
    warnings: list[str] = []
    provenance: list[dict[str, Any]] = []

    scanned = [
        number
        for number, text in enumerate(page_texts, start=1)
        if len(text.strip()) < settings.min_chars_per_page
    ]
    ocr_used = False
    if scanned:
        if settings.ocr_enabled and ocr_available():
            recognised = ocr_pdf_pages(pdf_bytes, scanned, dpi=settings.ocr_dpi)
            for number, text in recognised.items():
                page_texts[number - 1] = text
            if recognised:
                rows = []
                for index, text in enumerate(page_texts, start=1):
                    rows.extend((index, line.strip()) for line in text.splitlines() if line.strip())
                ocr_used = True
                warnings.append(
                    "Pagine lette via OCR: " + ", ".join(str(n) for n in sorted(recognised)) + "."
                )
        if not ocr_used:
            warnings.append(
                "Le pagine "
                + ", ".join(str(n) for n in scanned)
                + " non hanno un text layer e l'OCR è disattivato: contenuto incompleto."
            )

    header: list[Row] = []
    sections: dict[str, list[Row]] = {}
    titles: dict[str, str] = {}
    current: str | None = None
    for page, line in rows:
        key = _section_key(line)
        if key:
            current = key
            sections.setdefault(key, [])
            titles.setdefault(key, line.strip().rstrip(":"))
            continue
        if current is None:
            header.append((page, line))
        else:
            sections[current].append((page, line))

    if not sections:
        warnings.append(
            "Nessuna sezione riconosciuta: il testo è disponibile solo in 'text' e 'sections'."
        )

    basics = _basics(header, provenance, warnings)
    _contact_details(sections.get("contacts", []), basics, provenance)
    if settings.photo_enabled:
        try:
            from app.photo import extract_profile_photo

            photo = extract_profile_photo(
                pdf_bytes, dpi=settings.photo_dpi, offset=settings.photo_offset
            )
        except Exception:  # noqa: BLE001 - the photo is optional
            photo = None
        if photo:
            basics["photo"] = photo
            provenance.append(
                {
                    "source": "pdf:image",
                    "method": "face-detector:yunet",
                    "reference": "p.1",
                    "confidence": 0.6,
                    "field": "basics.photo",
                }
            )

    summary_blocks = sections.get("summary", [])
    summary = " ".join(BULLET_RE.sub("", line).strip() for _, line in summary_blocks).strip()
    if summary:
        provenance.append(
            _prov("summary", summary_blocks[0][0], titles.get("summary", "summary"), 0.65)
        )

    work = _timeline(
        sections.get("work", []),
        prefix="work",
        section_title=titles.get("work", "esperienza"),
        provenance=provenance,
    )
    timeline_education = _timeline(
        sections.get("education", []),
        prefix="education",
        section_title=titles.get("education", "istruzione"),
        provenance=provenance,
    )
    education = [
        {
            "degree": entry["role"],
            "institution": entry["company"],
            "start": entry["start"],
            "end": entry["end"],
            "details": entry["highlights"],
        }
        for entry in timeline_education
    ]

    fallback_sections = [
        {
            "title": titles.get(key, key),
            "lines": [line for _, line in sections.get(key, [])],
        }
        for key in [*_FALLBACK_SECTIONS, *sections.keys()]
        if key in sections
        and key not in {"summary", "work", "education", "skills", "languages"}
        and key not in _SKIP_FALLBACK
    ]
    # De-duplicate while keeping the document order.
    seen_titles: set[str] = set()
    sections_out: list[dict[str, Any]] = []
    for section in fallback_sections:
        if section["title"] in seen_titles:
            continue
        seen_titles.add(section["title"])
        sections_out.append(section)

    text = "\n".join(page_texts).strip()
    document = CvDocument.model_validate(
        {
            "basics": basics,
            "summary": summary or None,
            "work": work,
            "education": education,
            "skills": _skills(sections.get("skills", []), provenance),
            "languages": _languages(sections.get("languages", []), provenance),
            "sections": sections_out,
            "text": text,
            "language": language,
            "meta": {"pages": pages, "scanned_pages": scanned, "ocr_used": ocr_used},
        }
    ).model_dump()

    return Extraction(
        document=document,
        provenance=provenance,
        warnings=warnings,
        pages=pages,
        ocr_used=ocr_used,
        scanned_pages=scanned,
    )
