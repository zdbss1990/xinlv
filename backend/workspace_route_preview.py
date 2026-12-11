"""Shared route scoring for chat and the read-only workbench preview."""
import os
import re
import unicodedata
from functools import lru_cache
from hashlib import blake2s
from pathlib import Path

from workspace_routing import CONDITION_KEYS

ROUTES = {
    "commute_check": ("地铁到公司要多久", "从家到面试地点坐公交多长时间", "核对这个岗位的通勤时间", "每天开车上班要几分钟"),
    "resume_optimize": ("帮我优化简历", "润色简历的项目经历", "改写工作经历突出个人贡献", "给这份简历做总体评分"),
    "interview_prep": ("准备后端岗位的面试", "面试时怎么介绍这个项目", "帮我出几道模拟面试题", "我想练习面试追问"),
    "job_search": ("按薪资筛选北京的岗位", "帮我找前端工作", "有哪些适合我的招聘职位", "筛一筛远程岗位"),
    "outside_scope": ("我今天吃啥了", "今天晚饭吃什么", "明天会下雨吗", "推荐一部周末看的电影", "你今年几岁", "请问你多大年纪", "你出生在哪一年", "你现在是什么年龄"),
}

MIN_SCORE = .32
MIN_MARGIN = .12
DIMENSIONS = 2048


@lru_cache(maxsize=1)
def build_router():
    from semantic_router import IndexedRouter, Route
    from semantic_router.encoders import DenseEncoder

    class LocalCharacterEncoder(DenseEncoder):
        name: str = "local-zh-char-ngrams"
        score_threshold: float = 0.0

        def __call__(self, docs):
            vectors = []
            for doc in docs:
                normalized = re.sub(r"[^a-z0-9\u3400-\u9fff]", "", unicodedata.normalize("NFKC", doc).lower())
                vector = [0.0] * DIMENSIONS
                for width in (2, 3):
                    for index in range(len(normalized) - width + 1):
                        token = normalized[index:index + width].encode()
                        slot = int.from_bytes(blake2s(token, digest_size=4).digest(), "big") % (DIMENSIONS - 1)
                        vector[slot] += 1
                if not any(vector):
                    vector[-1] = 1.0
                vectors.append(vector)
            return vectors

    model_dir = os.getenv("XINGLV_ROUTE_MODEL_DIR")
    if model_dir:
        from semantic_router.encoders import LocalEncoder
        directory = Path(model_dir).expanduser().resolve()
        if not directory.is_dir():
            raise ValueError("ROUTING_MODEL_DIRECTORY_MISSING")
        encoder = LocalEncoder(name=str(directory), device="cpu")
    else:
        encoder = LocalCharacterEncoder()
    return IndexedRouter(
        encoder=encoder,
        routes=[Route(name=name, utterances=list(samples)) for name, samples in ROUTES.items()],
        top_k=sum(map(len, ROUTES.values())),
        aggregation="max",
    )


def score_route(tag, text):
    if tag not in CONDITION_KEYS or not text.strip():
        raise ValueError("INVALID_ROUTE_PREVIEW_INPUT")
    router = build_router()
    choices = router(text, limit=None, threshold=0.0, return_utterances=True)
    candidates = [{"tag": item.name, "score": round(float(item.confidence), 4),
                   "example": item.matched_utterances[0].text if item.matched_utterances else None}
                  for item in choices]
    leading = candidates[0] if candidates else None
    runner_up = candidates[1]["score"] if len(candidates) > 1 else 0
    selected = leading["tag"] if leading and leading["score"] >= MIN_SCORE and leading["score"] - runner_up >= MIN_MARGIN else None

    if selected == "outside_scope":
        decision, target = ("continue", None) if tag == "free_chat" else ("offer_free_chat", "free_chat")
    elif not selected:
        decision, target = "clarify", None
    elif selected == tag:
        decision, target = "continue", None
    else:
        decision, target = "suggest_switch", selected
    return {
        "first_hop": tag, "decision": decision, "suggested_tag": target,
        "current_tag_score": next((item["score"] for item in candidates if item["tag"] == tag), None),
        "candidates": candidates[:3], "threshold": MIN_SCORE, "min_margin": MIN_MARGIN,
        "encoder": "local-embedding" if os.getenv("XINGLV_ROUTE_MODEL_DIR") else "local-zh-char-ngrams",
    }


def preview_route(tag, text):
    return {**score_route(tag, text), "generation_called": False, "chat_saved": False}
