"""Normalised CV structure ("JSON Resume" flavoured).

The same model is produced by extraction and accepted by rendering, so a
tailored version can round-trip through the service without translation.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class Basics(BaseModel):
    name: str | None = None
    headline: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[str] = Field(default_factory=list)
    # Small JPEG data URL extracted from the first page, when a face is found.
    photo: str | None = None


class WorkEntry(BaseModel):
    role: str | None = None
    company: str | None = None
    location: str | None = None
    start: str | None = None
    end: str | None = None
    highlights: list[str] = Field(default_factory=list)


class EducationEntry(BaseModel):
    degree: str | None = None
    institution: str | None = None
    start: str | None = None
    end: str | None = None
    details: list[str] = Field(default_factory=list)


class SkillGroup(BaseModel):
    label: str | None = None
    keywords: list[str] = Field(default_factory=list)


class LanguageEntry(BaseModel):
    language: str
    level: str | None = None


class Section(BaseModel):
    title: str
    lines: list[str] = Field(default_factory=list)


class CvMeta(BaseModel):
    pages: int = 0
    scanned_pages: list[int] = Field(default_factory=list)
    ocr_used: bool = False


class CvDocument(BaseModel):
    """A CV as data. ``text`` keeps the original wording so nothing is lost."""

    basics: Basics = Field(default_factory=Basics)
    summary: str | None = None
    work: list[WorkEntry] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    skills: list[SkillGroup] = Field(default_factory=list)
    languages: list[LanguageEntry] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    text: str = ""
    language: str | None = None
    meta: CvMeta = Field(default_factory=CvMeta)
