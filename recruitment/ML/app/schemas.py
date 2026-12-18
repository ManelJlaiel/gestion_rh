import re
from typing import Any

from pydantic import BaseModel, Field, field_validator


def _coerce_str_list(value: Any, *, split_commas: bool = False) -> list[str]:
    """Normalize LLM outputs (str, None, or dirty list) into list[str]."""
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if split_commas:
            return [part.strip() for part in re.split(r"[,;\n]+", text) if part.strip()]
        # Split multiline bullet lists if present, otherwise wrap single string as 1-item list
        lines = [re.sub(r"^[-•*]\s*", "", ln).strip() for ln in text.splitlines() if ln.strip()]
        return lines if lines else [text]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if item is not None and str(item).strip()]
    return [str(value).strip()] if str(value).strip() else []


class PersonalInfo(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | int | None = None
    location: str | None = None


class Education(BaseModel):
    degree: str | None = None
    institution: str | None = None
    graduation_year: str | int | None = None


class Experience(BaseModel):
    company: str | None = None
    job_title: str | None = None
    duration: str | int | None = None
    responsibilities: list[str] = Field(default_factory=list)

    @field_validator("responsibilities", mode="before")
    @classmethod
    def normalize_responsibilities(cls, v: Any) -> list[str]:
        return _coerce_str_list(v, split_commas=False)


class Language(BaseModel):
    name: str
    level: str | None = None


class Project(BaseModel):
    name: str | None = None
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)
    role: str | None = None
    duration: str | int | None = None

    @field_validator("technologies", mode="before")
    @classmethod
    def normalize_technologies(cls, v: Any) -> list[str]:
        return _coerce_str_list(v, split_commas=True)


class CandidateProfile(BaseModel):
    personal_info: PersonalInfo = Field(default_factory=PersonalInfo)
    professional_title: str | None = None
    summary: str | None = None
    education: list[Education] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[Language] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)

    @field_validator("personal_info", mode="before")
    @classmethod
    def normalize_personal_info(cls, v: Any) -> Any:
        return {} if v is None else v

    @field_validator("skills", "certifications", mode="before")
    @classmethod
    def normalize_string_lists(cls, v: Any) -> list[str]:
        return _coerce_str_list(v, split_commas=True)

    @field_validator("languages", mode="before")
    @classmethod
    def normalize_languages(cls, v: Any) -> list[Any]:
        if not v:
            return []
        if isinstance(v, str):
            return [{"name": item.strip()} for item in re.split(r"[,;\n]+", v) if item.strip()]
        if isinstance(v, dict):
            return [v] if v.get("name") else []
        if isinstance(v, list):
            normalized = []
            for item in v:
                if isinstance(item, str) and item.strip():
                    normalized.append({"name": item.strip()})
                elif isinstance(item, dict) and item.get("name"):
                    normalized.append(item)
            return normalized
        return []

    @field_validator("education", "experience", "projects", mode="before")
    @classmethod
    def normalize_object_lists(cls, v: Any) -> list[Any]:
        if not v:
            return []
        if isinstance(v, dict):
            return [v]
        if isinstance(v, list):
            return [item for item in v if isinstance(item, dict)]
        return []


class JobRequirements(BaseModel):
    title: str
    description: str | None = None
    skills: list[str] = Field(default_factory=list)
    min_experience: str | None = None
    education_level: str | None = None
    certifications: list[str] = Field(default_factory=list)

    @field_validator("skills", "certifications", mode="before")
    @classmethod
    def normalize_job_lists(cls, v: Any) -> list[str]:
        return _coerce_str_list(v, split_commas=True)


class MatchInsights(BaseModel):
    ai_explanation: str = ""
    project_relevance: str = ""
    strengths: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)

    @field_validator("ai_explanation", "project_relevance", mode="before")
    @classmethod
    def normalize_text_fields(cls, v: Any) -> str:
        return "" if v is None else str(v)

    @field_validator("strengths", "recommendations", mode="before")
    @classmethod
    def normalize_insight_lists(cls, v: Any) -> list[str]:
        return _coerce_str_list(v, split_commas=False)


class MatchingRequest(BaseModel):
    candidate: CandidateProfile
    job: JobRequirements