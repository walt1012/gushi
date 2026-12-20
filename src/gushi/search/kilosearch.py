"""Kilo search fallback for Qianfan.

Kilo is primarily an LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when Qianfan is unavailable or
misconfigured. URLs are validated before being returned.

Unlike Qianfan (a dedicated search API that takes one query per request),
Kilo is a general chat model and can handle multiple query intents in a
single request via the merged-search mixin, saving free-tier API quota.
"""

from typing import Any

from gushi.search.base import BaseSearch, USER_AGENT, clean, public_url
from gushi.search.merged_search_mixin import MergedSearchMixin
from gushi.utils import RateLimiter

# Kilo AI Gateway (official endpoint per https://kilo.ai/docs/gateway)
ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"

KILO_SEARCH_MODELS = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "kilo-auto/free",
)

# System prompt for merged multi-intent search via Kilo chat API.
KILO_MERGED_SEARCH_SYSTEM_PROMPT = (
    "你是一个专注于河南省固始县本地新闻的中文搜索引擎。"
    "用户会给出多个查询方面，请每个方面返回 2-3 条搜索结果。"
    "每个结果必须包含 url、title、snippet、category 四个字段。"
    "url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。"
    "title 和 snippet 必须是中文，与固始县相关。"
    "category 是查询所属的方面，如 招聘就业、教育学校、便民活动等。"
    "如果某个方面没有相关结果，该方面返回空数组。"
    "输出只包含 JSON，不要包含 Markdown 代码块标记。"
)


class KiloSearch(MergedSearchMixin, BaseSearch):
    ENDPOINT = ENDPOINT
    MODELS = KILO_SEARCH_MODELS
    DEFAULT_MODEL = KILO_SEARCH_MODELS[0]
    PROVIDER_NAME = "Kilo"
    MERGED_SEARCH_SYSTEM_PROMPT = KILO_MERGED_SEARCH_SYSTEM_PROMPT
