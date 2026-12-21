"""OpenRouter search fallback for Kilo.

OpenRouter is a general LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when both Qianfan and Kilo are
unavailable or return no results.  Like Kilo, OpenRouter supports merged
multi-intent queries via the merged-search mixin, batching several failed
Qianfan queries into a single LLM call to save free-tier API quota.

Results are generated from the model's own knowledge; returned URLs are
validated but may still be invalid or unreachable.
"""

from gushi.config import OPENROUTER_ENDPOINT
from gushi.search.base import BaseSearch
from gushi.search.merged_search_mixin import MergedSearchMixin

# OpenRouter models suitable for lightweight search-result generation.
OPENROUTER_SEARCH_MODELS = (
    "~z-ai/glm-latest:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "openrouter/free",
)

# System prompt for merged multi-intent search via OpenRouter chat API.
OPENROUTER_MERGED_SEARCH_SYSTEM_PROMPT = (
    "你是一个专注于河南省固始县本地新闻的中文搜索引擎。"
    "用户会给出多个查询方面，请每个方面返回 2-3 条搜索结果。"
    "每个结果必须包含 url、title、snippet、category 四个字段。"
    "url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。"
    "title 和 snippet 必须是中文，与固始县相关。"
    "category 是查询所属的方面，如 招聘就业、教育学校、便民活动等。"
    "如果某个方面没有相关结果，该方面返回空数组。"
    "输出只包含 JSON，不要包含 Markdown 代码块标记。"
)


class OpenRouterSearch(MergedSearchMixin, BaseSearch):
    ENDPOINT = OPENROUTER_ENDPOINT
    MODELS = OPENROUTER_SEARCH_MODELS
    DEFAULT_MODEL = OPENROUTER_SEARCH_MODELS[0]
    PROVIDER_NAME = "OpenRouter"
    MERGED_SEARCH_SYSTEM_PROMPT = OPENROUTER_MERGED_SEARCH_SYSTEM_PROMPT
