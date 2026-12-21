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


class BoundedCandidateSelection(CandidateSelection):
    request_key: str = Field(min_length=1, max_length=100)


class CandidateSelectionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selections: list[BoundedCandidateSelection] = Field(max_length=20)


# Google receives deliberately compact schemas. Strict constraints, defaults,
# and semantic validation remain in the Pydantic models above and are applied
# to every response after it is returned.
PROVIDER_EXTRACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "language": {"type": "string", "enum": ["en", "ne", "ne-romanized", "mixed", "unknown"]},
        "occupations": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {
            "phrase": {"type": "string"}, "normalized_english": {"type": "string"}, "explicit": {"type": "boolean"},
        }, "required": ["phrase", "normalized_english", "explicit"]}},
        "skills": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {
            "phrase": {"type": "string"}, "normalized_english": {"type": "string"},
            "requirement": {"type": "string", "enum": ["claimed", "required", "preferred", "unspecified"]},
            "evidence": {"type": "string", "enum": ["explicit", "inferred"]}, "negated": {"type": "boolean"},
        }, "required": ["phrase", "normalized_english", "requirement", "evidence", "negated"]}},
        "experience": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {
            "phrase": {"type": "string"}, "years": {"anyOf": [{"type": "number"}, {"type": "null"}]},
            "explicit": {"type": "boolean"},
        }, "required": ["phrase", "years", "explicit"]}},
        "qualifications": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {
            "phrase": {"type": "string"}, "explicit": {"type": "boolean"},
        }, "required": ["phrase", "explicit"]}},
        "unresolved_terms": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["language", "occupations", "skills", "experience", "qualifications", "unresolved_terms"],
}

PROVIDER_SELECTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "selected_identifier": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "relation": {"type": "string", "enum": ["equivalent", "broader", "narrower", "related", "none"]},
        "rationale": {"type": "string"},
    },
    "required": ["selected_identifier", "relation", "rationale"],
}

PROVIDER_SELECTION_BATCH_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "selections": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "request_key": {"type": "string"},
                "selected_identifier": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "relation": {"type": "string", "enum": ["equivalent", "broader", "narrower", "related", "none"]},
                "rationale": {"type": "string"},
            },
            "required": ["request_key", "selected_identifier", "relation", "rationale"],
        }},
    },
    "required": ["selections"],
}
