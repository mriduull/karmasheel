"""Strict provider response schemas. Model output is never trusted directly."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExtractedOccupation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phrase: str = Field(min_length=1, max_length=200)
    normalized_english: str = Field(min_length=1, max_length=200)
    explicit: bool


class ExtractedSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phrase: str = Field(min_length=1, max_length=200)
    normalized_english: str = Field(min_length=1, max_length=200)
    requirement: Literal["claimed", "required", "preferred", "unspecified"]
    evidence: Literal["explicit", "inferred"]
    negated: bool = False


class ExperienceStatement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phrase: str = Field(min_length=1, max_length=300)
    years: float | None = Field(default=None, ge=0, le=80)
    explicit: bool


class QualificationStatement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phrase: str = Field(min_length=1, max_length=300)
    explicit: bool


class MultilingualExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["en", "ne", "ne-romanized", "mixed", "unknown"]
    occupations: list[ExtractedOccupation] = Field(default_factory=list, max_length=10)
    skills: list[ExtractedSkill] = Field(default_factory=list, max_length=30)
    experience: list[ExperienceStatement] = Field(default_factory=list, max_length=10)
    qualifications: list[QualificationStatement] = Field(default_factory=list, max_length=10)
    unresolved_terms: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("unresolved_terms")
    @classmethod
    def bound_terms(cls, values):
        if any(not value.strip() or len(value) > 200 for value in values):
            raise ValueError("Unresolved terms must contain 1 to 200 characters.")
        return values


class CandidateSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_identifier: str | None = Field(default=None, max_length=500)
    relation: Literal["equivalent", "broader", "narrower", "related", "none"]
    rationale: str = Field(max_length=500)
