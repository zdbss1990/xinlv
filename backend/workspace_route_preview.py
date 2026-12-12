"""Shared route scoring for chat and the read-only workbench preview."""
import os
import re
import unicodedata
from functools import lru_cache
from hashlib import blake2s
from pathlib import Path

from workspace_routing import CONDITION_KEYS

ROUTES = {
    "commute_check": ("地铁到公司要多久", "从家到面试地点坐公交多长时间", "核对这个岗位的通勤时间", "每天开车上班要几分钟", "核对出发地到目标地址的通勤时间"),
    "resume_optimize": ("帮我优化简历", "润色简历的项目经历", "改写工作经历突出个人贡献", "给这份简历做总体评分"),
    "interview_prep": ("准备后端岗位的面试", "面试时怎么介绍这个项目", "帮我出几道模拟面试题", "我想练习面试追问"),
    "job_search": ("按薪资筛选北京的岗位", "帮我找前端工作", "有哪些适合我的招聘职位", "筛一筛远程岗位", "按已选条件筛选岗位"),
    "outside_scope": ("我今天吃啥了", "今天晚饭吃什么", "明天会下雨吗", "推荐一部周末看的电影", "你今年几岁", "请问你多大年纪", "你出生在哪一年", "你现在是什么年龄"),
}

MIN_SCORE = .32
CONTINUE_SCORE = .32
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


def decide_scores(tag, candidates, *, continue_score=CONTINUE_SCORE,
                  switch_score=MIN_SCORE, min_margin=MIN_MARGIN):
    """Compare the chosen mode with the strongest alternative; weak matches never auto-switch."""
    ranked = sorted(candidates, key=lambda item: item["score"], reverse=True)
    leading = ranked[0] if ranked else None
    current = next((item["score"] for item in ranked if item["tag"] == tag), None)
    alternative = next((item for item in ranked if item["tag"] != tag), None)
    other_score = alternative["score"] if alternative else None
    other_runner = next((item["score"] for item in ranked
                         if item["tag"] != tag and item["tag"] != alternative["tag"]), 0) if alternative else 0
    gap = other_score - current if other_score is not None and current is not None else None
    # Both the selected mode and all other candidates remain visible, even when a tie occurs.
    clear_alternative = bool(alternative and other_score >= switch_score
                             and other_score - other_runner >= min_margin
                             and (gap is None or gap >= min_margin))
    if clear_alternative:
        if alternative["tag"] == "outside_scope":
            decision, target = ("continue", None) if tag == "free_chat" else ("offer_free_chat", "free_chat")
        else:
            decision, target = "suggest_switch", alternative["tag"]
    elif current is not None and current >= continue_score:
        decision, target = "continue", None
    else:
        decision, target = "clarify", None
    return {
        "first_hop": tag, "selected_tag": tag, "detected_tag": leading["tag"] if leading else None,
        "decision": decision, "suggested_tag": target, "current_tag_score": current,
        "alternative_tag": alternative["tag"] if alternative else None, "alternative_score": other_score,
        "score_gap": round(gap, 4) if gap is not None else None,
        "candidates": ranked, "threshold": switch_score, "continue_threshold": continue_score,
        "min_margin": min_margin,
    }


def score_route(tag, text):
    if tag not in CONDITION_KEYS or not text.strip():
        raise ValueError("INVALID_ROUTE_PREVIEW_INPUT")
    router = build_router()
    choices = router(text, limit=None, threshold=0.0, return_utterances=True)
    candidates = [{"tag": item.name, "score": round(float(item.confidence), 4),
                   "example": item.matched_utterances[0].text if item.matched_utterances else None}
                  for item in choices]
    return {**decide_scores(tag, candidates),
            "encoder": "local-embedding" if os.getenv("XINGLV_ROUTE_MODEL_DIR") else "local-zh-char-ngrams"}


def preview_route(tag, text):
    return {**score_route(tag, text), "generation_called": False, "chat_saved": False}
