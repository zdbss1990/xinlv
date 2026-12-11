"""Workbench entry selection and conservative, deterministic conflict checks."""
import re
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

# Match a whole standalone question so quoted interview prompts remain in their business mode.
OFF_TOPIC_QUESTION = re.compile(
    r"(?:我?(?:今天|中午|晚上)?吃(?:啥|什么)(?:了|好)?|"
    r"(?:请问[，, ]*)?你(?:(?:今年|现在)[ ]*)?(?:多大(?:年纪)?(?:了)?|几岁(?:了)?|多少岁(?:了)?))[？?。！! ]*"
)


def entry_action(tag, text):
    if tag in (None, "free_chat"):
        return None
    commute = re.search(r"(地铁|通勤|公交|开车).{0,18}(多久|多长|分钟|怎么走)|核对.{0,6}通勤", text)
    resume = re.search(r"(润色|优化|改写|修改).{0,8}简历|简历.{0,8}(润色|优化|改写|修改)", text)
    if commute and not resume and tag != "commute_check":
        return {"decision": "suggest_switch", "target_tag": "commute_check", "title": "切换到核对通勤？"}
    if resume and not commute and tag != "resume_optimize":
        return {"decision": "suggest_switch", "target_tag": "resume_optimize", "title": "切换到简历优化？"}
    if OFF_TOPIC_QUESTION.fullmatch(text.strip()):
        return {"decision": "offer_free_chat", "target_tag": "free_chat", "title": "切换到自由对话？"}
    return None
