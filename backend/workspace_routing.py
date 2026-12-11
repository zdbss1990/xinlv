"""Workbench entry selection and conservative, deterministic conflict checks."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Tag = Literal["job_search", "commute_check", "resume_optimize", "interview_prep", "free_chat"]

CONDITION_KEYS = {
    "job_search": {"city", "salary_min_k", "commute_max_minutes"},
    "commute_check": {"city", "commute_max_minutes"},
    "resume_optimize": set(),
    "interview_prep": set(),
    "free_chat": set(),
}


class Conditions(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    city: str | None = Field(default=None, min_length=1, max_length=40)
    salary_min_k: float | None = Field(default=None, ge=0, le=999)
    commute_max_minutes: int | None = Field(default=None, ge=0, le=300, strict=True)
