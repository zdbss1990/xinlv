"""Read-only local workbench routing preview. No chat or business execution."""
import re
import unicodedata
from functools import lru_cache
from hashlib import blake2s

from workspace_routing import CONDITION_KEYS, entry_action

ROUTES = {
    "commute_check": ("地铁到公司要多久", "从家到面试地点坐公交多长时间", "核对这个岗位的通勤时间", "每天开车上班要几分钟"),
    "resume_optimize": ("帮我优化简历", "润色简历的项目经历", "改写工作经历突出个人贡献", "给这份简历做总体评分"),
    "interview_prep": ("准备后端岗位的面试", "面试时怎么介绍这个项目", "帮我出几道模拟面试题", "我想练习面试追问"),
    "job_search": ("按薪资筛选北京的岗位", "帮我找前端工作", "有哪些适合我的招聘职位", "筛一筛远程岗位"),
    "outside_scope": ("我今天吃啥了", "今天晚饭吃什么", "明天会下雨吗", "推荐一部周末看的电影", "你今年几岁", "请问你多大年纪"),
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

    return IndexedRouter(
        encoder=LocalCharacterEncoder(),
        routes=[Route(name=name, utterances=list(samples)) for name, samples in ROUTES.items()],
        top_k=sum(map(len, ROUTES.values())),
        aggregation="max",
    )


def preview_route(tag, text):
    if tag not in CONDITION_KEYS or not text.strip():
        raise ValueError("INVALID_ROUTE_PREVIEW_INPUT")
    choices = build_router()(text, limit=3, threshold=0.0, return_utterances=True)
    candidates = [{"tag": item.name, "score": round(float(item.confidence), 4),
                   "example": item.matched_utterances[0].text if item.matched_utterances else None}
                  for item in choices]
    leading = candidates[0] if candidates else None
    runner_up = candidates[1]["score"] if len(candidates) > 1 else 0
    selected = leading["tag"] if leading and leading["score"] >= MIN_SCORE and leading["score"] - runner_up >= MIN_MARGIN else None

    explicit = entry_action(tag, text.strip()) if tag != "free_chat" else None
    if explicit and selected not in {None, tag, "outside_scope", explicit["target_tag"]}:
        decision, target = "clarify", None
    elif explicit and explicit["decision"] == "suggest_switch" and selected != explicit["target_tag"]:
        decision, target = "clarify", None
    elif explicit:
        decision, target = explicit["decision"], explicit["target_tag"]
    elif selected == "outside_scope":
        decision, target = ("continue", None) if tag == "free_chat" else ("offer_free_chat", "free_chat")
    elif not selected:
        decision, target = "clarify", None
    elif selected == tag:
        decision, target = "continue", None
    else:
        decision, target = "suggest_switch", selected
    return {
        "first_hop": tag, "decision": decision, "suggested_tag": target,
        "candidates": candidates, "threshold": MIN_SCORE, "min_margin": MIN_MARGIN,
        "encoder": "local-zh-char-ngrams", "generation_called": False, "chat_saved": False,
    }
