"""Centralized configuration and constants."""

import re
from datetime import timedelta, timezone

# Timezone
CHINA = timezone(timedelta(hours=8))

# Demo date for testing
DEMO_DAY = "2026-12-15"

# Edition settings
ISSUE_STORY_TARGET = 7
MODEL_CANDIDATE_LIMIT = 20

# Validation limits
DATE_ISO_LEN = 10
MIN_LEAD_TEXT_LEN = 45
MAX_WORD_SET_SIZE = 40
EVIDENCE_LEN_MIN = 8
EVIDENCE_LEN_MAX = 72
HEADLINE_LEN_MIN = 1
HEADLINE_LEN_MAX = 60
PARAGRAPHS_MIN = 1
PARAGRAPHS_MAX = 2
PARAGRAPH_LEN_MAX = 360
MIN_GRAM_OVERLAP = 8
MIN_PASSAGE_WORDS = 20
REREAD_MIN_LEAD_TEXT_LEN = 45

# Search provider limits
MAX_CALLS = 16
MAX_SECONDS = 180
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20
TIMEOUT_FAILURE_THRESHOLD = 3

# Rate-limit backoff (seconds) for 429 / transient failures on free APIs
RATE_LIMIT_BACKOFF = (2, 5, 10, 20)
MAX_RETRY_AFTER_SECONDS = 30

# Editorial (draft) limits
EDITORIAL_MAX_TOKENS = 12000
EDITORIAL_BATCH_SIZE = 30
EDITORIAL_CONNECT_TIMEOUT = 15
EDITORIAL_MAX_RETRIES = 1
EDITORIAL_TOTAL_TIMEOUT_SECONDS = 200

# User agent
USER_AGENT = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"

# Site configuration
SITES = {"wechat": "mp.weixin.qq.com", "douyin": "douyin.com"}

# Model endpoints
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
KILO_ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"
QIANFAN_ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"

# Per-endpoint rate limits (free tiers).  RPM = requests per minute.
# min_interval = 60 / RPM  ensures we never exceed the per-minute quota.
RATE_LIMITS: dict[str, dict[str, float]] = {
    # Google AI Studio (Gemini) - free tier ~15 RPM for most models
    GEMINI_ENDPOINT: {"max_rpm": 12, "min_interval": 5.0},
    # OpenRouter - free models ~10-30 RPM depending on model
    OPENROUTER_ENDPOINT: {"max_rpm": 8, "min_interval": 8.0},
    # Kilo AI Gateway - free tier conservative
    KILO_ENDPOINT: {"max_rpm": 10, "min_interval": 6.0},
    # Qianfan AI Search - conservative for free tier
    QIANFAN_ENDPOINT: {"max_rpm": 12, "min_interval": 5.0},
    # Groq - free tier: 10 RPM per model (official)
    GROQ_ENDPOINT: {"max_rpm": 9, "min_interval": 7.0},
}

# Model IDs
NEMOTRON_ULTRA_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"

DEFAULT_GEMINI_MODELS = (
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemma-4-31b-it",
)

KILO_MODELS = (
    (NEMOTRON_ULTRA_MODEL, None),
    ("nvidia/nemotron-3.5-super-vl:free", None),
    ("kilo-auto/free", None),
)

KILO_SEARCH_MODELS = (
    NEMOTRON_ULTRA_MODEL,
    "nvidia/nemotron-3.5-super-vl:free",
    "kilo-auto/free",
)

GROQ_MODELS = (
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
)

OPENROUTER_MODELS = (
    ("~z-ai/glm-latest:free", "low"),
    (NEMOTRON_ULTRA_MODEL, None),
    ("openrouter/free", None),
)

# Lead detail labels
LEAD_DETAIL_LABELS = {
    "search_snippet": "搜索线索，未核实正文，不入稿",
    "listing_summary": "栏目摘要",
    "article_unavailable": "正文读取失败，保留栏目原文",
    "article_read": "正文已读取",
    "submitted_notice": "原文待核对",
}

# History settings
HISTORY_WINDOW_DAYS = 30

# Cover settings
MAX_COVER_BYTES = 2 * 1024 * 1024
MIN_COVER_WIDTH = 1200
MAX_TITLE_LEN = 42
WEEKLY_COVER_COUNT = 7

# WeChat settings
WECHAT_API = "https://api.weixin.qq.com/cgi-bin"
IP_ECHO = "https://api.ipify.org"
RETRYABLE_WECHAT_ERRORS = {40164, 40014, 40125, 42001, 42002}

# Wikimedia Commons
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
LANDSCAPE_SUBJECTS_PATTERN = (
    r"river|bridge|reservoir|ferry|park|country|street|sunset|view|"
    r"史河|淮河|水库|渡口|公园|日落|油菜花|大桥|广场|街景"
)

# Rendering constants
MASTHEAD = "固始生活"
MASTHEAD_FONT = "'Noto Serif SC','Songti SC','STSong',SimSun,serif"
TEXT_FONT = "'Noto Sans SC','PingFang SC','Microsoft YaHei',sans-serif"
INK = "#1e3037"
MUTED = "#52646b"
LINK = "#17656d"
RULE = "#d1dcde"
COVER_FILENAME = "cover.jpg"

# Search system prompt
SEARCH_SYSTEM_PROMPT = (
    "你是一个专注于河南省固始县本地新闻的中文搜索引擎。"
    "当前日期是 {current_date}。"
    "用户会给出一个查询词，请返回 JSON 格式的搜索结果数组。"
    "每个结果必须包含 url、title、snippet 三个字段。"
    "url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。"
    "title 和 snippet 必须是中文，与固始县相关。"
    "{site_hint}"
    "如果不确定或没有相关结果，返回空数组 []。"
    "输出只包含 JSON，不要包含 Markdown 代码块标记。"
)

# Editorial provider order (configurable via env)
DEFAULT_EDITORIAL_PROVIDER_ORDER = ["Kilo", "Google AI Studio", "OpenRouter"]

# Regex patterns
ROUTINE_PATTERN = re.compile(
    r"会议召开|会召开|召开.*会|研讨会|培训会|调研时|督导检查|党建|理论学习|梦想|随笔|评论[：:]"
)
SNOW_PATTERN = re.compile(r"清雪|除雪|扫雪|扫冰|闻雪而动|融雪|铲雪")
PUBLIC_SERVICE_PATTERN = re.compile(
    r"就业|招聘|带岗|停水|供水|供气|停电|通车|绕行|维修|招生|助学|义诊|补贴|救援|受困|送热饭|纠纷|地块|林地|排水|沟渠|农田"
)
NOISE_PATTERN = re.compile(
    r"报废车回收|上门修车|汽车送油|代开发票|加微[信号]|代金券|县长办公会|主持召开|理论学习|县委常委会|动员部署会|政府采购意向|人民政府门户网站"
)
LOCAL_PATTERN = re.compile(r"固始")
