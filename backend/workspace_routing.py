"""Workbench entry selection and conservative, deterministic conflict checks."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Tag = Literal["job_search", "commute_check", "resume_optimize", "interview_prep", "free_chat"]

CONDITION_KEYS = {
    "job_search": {"city", "region_codes", "salary_min_k", "salary_max_k", "commute_max_minutes", "job_title", "employment_type", "experience", "education", "industry", "company_size", "funding_stage", "company_name"},
    "commute_check": {"city", "origin_point", "destination_point", "commute_max_minutes", "origin", "destination", "travel_mode"},
    "resume_optimize": set(),
    "interview_prep": set(),
    "free_chat": set(),
}


class MapPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Conditions(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    region_codes: list[str] | None = Field(default=None, min_length=1, max_length=3)
    origin_point: MapPoint | None = None
    destination_point: MapPoint | None = None
    city: str | None = Field(default=None, min_length=1, max_length=40)
    salary_min_k: float | None = Field(default=None, ge=0, le=999)
    commute_max_minutes: int | None = Field(default=None, ge=0, le=300, strict=True)
    salary_max_k: float | None = Field(default=None, ge=0, le=999)
    job_title: str | None = Field(default=None, min_length=1, max_length=100)
    employment_type: str | None = Field(default=None, min_length=1, max_length=40)
    experience: str | None = Field(default=None, min_length=1, max_length=40)
    education: str | None = Field(default=None, min_length=1, max_length=40)
    industry: str | None = Field(default=None, min_length=1, max_length=80)
    company_size: str | None = Field(default=None, min_length=1, max_length=40)
    funding_stage: str | None = Field(default=None, min_length=1, max_length=40)
    company_name: str | None = Field(default=None, min_length=1, max_length=100)
    origin: str | None = Field(default=None, min_length=1, max_length=200)
    destination: str | None = Field(default=None, min_length=1, max_length=200)
    travel_mode: Literal["transit", "driving", "cycling"] | None = None

    @model_validator(mode="after")
    def valid_salary_range(self):
        if self.region_codes and any(len(code) != 6 or not code.isascii() or not code.isdigit() for code in self.region_codes):
            raise ValueError("行政区划编码无效")
        if self.salary_min_k is not None and self.salary_max_k is not None and self.salary_min_k > self.salary_max_k:
            raise ValueError("最低月薪不能高于最高月薪")
        return self
