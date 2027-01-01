"""Centralized configuration and constants."""

import re
from datetime import timedelta, timezone
from pathlib import Path

# Repository root (gushi/config.py -> repo root).
PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Timezone
CHINA = timezone(timedelta(hours=8))

# Edition settings
ISSUE_STORY_TARGET = 7
MODEL_CANDIDATE_LIMIT = 30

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
PARAGRAPH_LEN_MIN = 10
PARAGRAPH_LEN_MAX = 360
STORY_LEN_MIN = 30
MIN_PASSAGE_WORDS = 20
# Minimum share of the shorter passage's n-grams that must appear in the other.
# Empirical: reprints score near 1.0, same-event rewrites around 0.4.
PASSAGE_SIMILARITY = 0.55
TOWNSHIP_LIMIT = 2
SOURCE_LIMIT = 2

# Words ending in 乡/镇/村 that describe a place type rather than a place name.
NON_PLACE_NAMES = frozenset(
    {
        "城乡",
        "城镇",
        "乡镇",
        "家乡",
        "返乡",
        "下乡",
        "老乡",
        "同乡",
        "农村",
        "乡村",
        "新村",
    }
)

# Gushi County township-level divisions, used for regional diversity.
GUSHI_TOWNSHIPS = (
    "蓼城街道",
    "番城街道",
    "秀水街道",
    "阳关街道",
    "东关街道",
    "南湖街道",
    "陈淋子镇",
    "黎集镇",
    "蒋集镇",
    "往流镇",
    "郭陆滩镇",
    "胡族铺镇",
    "方集镇",
    "三河尖镇",
    "段集镇",
    "张广庙镇",
    "汪棚镇",
    "分水亭镇",
    "石佛店镇",
    "陈集镇",
    "武庙集镇",
    "泉河铺镇",
    "祖师庙镇",
    "李店镇",
    "沙河铺镇",
    "徐集镇",
    "马堽集镇",
    "马堽集乡",
    "草庙集镇",
    "草庙集乡",
    "洪埠乡",
    "杨集乡",
    "南大桥乡",
    "赵岗乡",
    "张老埠乡",
    "丰港乡",
    "柳树店乡",
    "观堂乡",
)

# ===== Business-level configuration =====
# Each business owns its max processing time and output limits.

# News search (Qianfan queries + fallback)
SEARCH_MAX_TOTAL_SECONDS = 120
MERGED_SEARCH_TOTAL_SECONDS = 300

# On This Day history event
ON_THIS_DAY_MAX_TOTAL_SECONDS = 60

# Story deduplication across recent editions
STORY_HISTORY_WINDOW_DAYS = 14

# Lead normalization
NORMALIZE_MAX_TOTAL_SECONDS = 900

# Editorial drafting
EDITORIAL_MAX_TOKENS = 40000
EDITORIAL_PER_REQUEST_TOTAL_SECONDS = 1200

# ===== Provider-level configuration =====
# Shared by all providers and business request paths.
CONNECT_TIMEOUT = 5
TIMEOUT_FAILURE_THRESHOLD = 3

# Rate-limit backoff (seconds) for 429 / transient failures on free APIs
RATE_LIMIT_BACKOFF = (2, 5, 10, 20)
MAX_RETRY_AFTER_SECONDS = 30

# User agent
USER_AGENT = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"

# Site configuration
SITES = {"wechat": "mp.weixin.qq.com", "douyin": "douyin.com"}

# Chinese display names for common hosts that do not expose a publisher name
SOURCE_NAMES = {
    "yupao.com": "鱼泡网",
    "qituowang.com": "企拓网",
    "zfcg.henan.gov.cn": "河南政府采购网",
    "ccgp.gov.cn": "中国政府采购网",
    "henan.gov.cn": "河南省人民政府",
    "dahecube.com": "大河财立方",
    "mp.weixin.qq.com": "微信公众号",
    "douyin.com": "抖音",
    "baijiahao.baidu.com": "百家号",
    "toutiao.com": "今日头条",
    "sohu.com": "搜狐网",
    "163.com": "网易新闻",
    "qq.com": "腾讯网",
    "people.com.cn": "人民网",
    "xinhuanet.com": "新华网",
    "henandaily.cn": "河南日报",
    "hnr.cn": "河南日报",
    "zhihu.com": "知乎",
    "weibo.com": "微博",
    "ifeng.com": "凤凰网",
    "sina.com.cn": "新浪网",
    "sina.cn": "新浪网",
    "cnr.cn": "央广网",
    "cctv.com": "央视网",
    "eol.cn": "中国教育在线",
}

# Generic platform labels that do not identify a real publisher
WECHAT_GENERIC_SOURCES = {
    "无",
    "微信",
    "微信公众号",
    "微信公众平台",
    "腾讯网",
    "mp.weixin.qq.com",
}

# Provider endpoints, rate limits, and model IDs live in each provider module.

# Rendering constants
MASTHEAD = "固始生活"
INK = "#1e3037"
MUTED = "#52646b"
LINK = "#17656d"
RULE = "#d1dcde"
MASTHEAD_FONT = "'Noto Serif SC','Songti SC','STSong',SimSun,serif"
TEXT_FONT = "'Noto Sans SC','PingFang SC','Microsoft YaHei',sans-serif"

# Regex patterns
ROUTINE_PATTERN = re.compile(
    r"会议召开|会召开|召开.*会|研讨会|培训会|调研时|督导检查|党建|理论学习|梦想|随笔|评论[：:]"
)
SNOW_PATTERN = re.compile(r"清雪|除雪|扫雪|扫冰|闻雪而动|融雪|铲雪")
RECRUIT_PATTERN = re.compile(r"招聘|招工|带岗")
PUBLIC_SERVICE_PATTERN = re.compile(
    r"就业|招聘|带岗|停水|供水|供气|停电|通车|绕行|维修|招生|助学|义诊|补贴|救援|受困|送热饭|纠纷|地块|林地|排水|沟渠|农田"
)
NOISE_PATTERN = re.compile(
    r"报废车回收|上门修车|汽车送油|代开发票|加微[信号]|代金券|县长办公会|主持召开|理论学习|县委常委会|动员部署会|政府采购意向|人民政府门户网站"
)
LOCAL_PATTERN = re.compile(r"固始")

# Lead detail labels
LEAD_DETAIL_LABELS = {
    "search_snippet": "搜索线索，未核实正文，不入稿",
    "listing_summary": "栏目摘要",
    "article_unavailable": "正文读取失败，保留栏目原文",
    "article_read": "正文已读取",
    "submitted_notice": "原文待核对",
}


def validate_config() -> None:
    """Validate static configuration invariants and fail fast on bad values."""
    errors: list[str] = []

    positive = {
        "ISSUE_STORY_TARGET": ISSUE_STORY_TARGET,
        "MODEL_CANDIDATE_LIMIT": MODEL_CANDIDATE_LIMIT,
        "MIN_LEAD_TEXT_LEN": MIN_LEAD_TEXT_LEN,
        "MAX_WORD_SET_SIZE": MAX_WORD_SET_SIZE,
        "STORY_LEN_MIN": STORY_LEN_MIN,
        "TOWNSHIP_LIMIT": TOWNSHIP_LIMIT,
        "SOURCE_LIMIT": SOURCE_LIMIT,
        "SEARCH_MAX_TOTAL_SECONDS": SEARCH_MAX_TOTAL_SECONDS,
        "MERGED_SEARCH_TOTAL_SECONDS": MERGED_SEARCH_TOTAL_SECONDS,
        "ON_THIS_DAY_MAX_TOTAL_SECONDS": ON_THIS_DAY_MAX_TOTAL_SECONDS,
        "STORY_HISTORY_WINDOW_DAYS": STORY_HISTORY_WINDOW_DAYS,
        "NORMALIZE_MAX_TOTAL_SECONDS": NORMALIZE_MAX_TOTAL_SECONDS,
        "EDITORIAL_MAX_TOKENS": EDITORIAL_MAX_TOKENS,
        "EDITORIAL_PER_REQUEST_TOTAL_SECONDS": EDITORIAL_PER_REQUEST_TOTAL_SECONDS,
        "CONNECT_TIMEOUT": CONNECT_TIMEOUT,
        "TIMEOUT_FAILURE_THRESHOLD": TIMEOUT_FAILURE_THRESHOLD,
        "MAX_RETRY_AFTER_SECONDS": MAX_RETRY_AFTER_SECONDS,
    }
    for name, value in positive.items():
        if value <= 0:
            errors.append(f"{name} must be positive (got {value})")

    ranges = (
        ("EVIDENCE_LEN_MIN", EVIDENCE_LEN_MIN, "EVIDENCE_LEN_MAX", EVIDENCE_LEN_MAX),
        ("HEADLINE_LEN_MIN", HEADLINE_LEN_MIN, "HEADLINE_LEN_MAX", HEADLINE_LEN_MAX),
        ("PARAGRAPHS_MIN", PARAGRAPHS_MIN, "PARAGRAPHS_MAX", PARAGRAPHS_MAX),
        ("PARAGRAPH_LEN_MIN", PARAGRAPH_LEN_MIN, "PARAGRAPH_LEN_MAX", PARAGRAPH_LEN_MAX),
    )
    for low_name, low, high_name, high in ranges:
        if low > high:
            errors.append(f"{low_name} must not exceed {high_name} ({low} > {high})")

    if MODEL_CANDIDATE_LIMIT < ISSUE_STORY_TARGET:
        errors.append("MODEL_CANDIDATE_LIMIT must be at least ISSUE_STORY_TARGET")
    if not RATE_LIMIT_BACKOFF or any(delay <= 0 for delay in RATE_LIMIT_BACKOFF):
        errors.append("RATE_LIMIT_BACKOFF must contain positive delays")
    if not GUSHI_TOWNSHIPS:
        errors.append("GUSHI_TOWNSHIPS must not be empty")

    if errors:
        raise ValueError("Invalid configuration: " + "; ".join(errors))
