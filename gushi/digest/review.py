"""Render the human-readable source and editorial review report."""

from html import escape

from gushi.digest.sources import LEAD_DETAIL_LABELS


def review_text(checks, leads, problems, model_status, drafts, selected, candidates, excluded):
    lines = ["# 采集与核对", "", model_status, "", "## 栏目状态", ""]
    for name, status in checks:
        lines.extend([f"{name} · {status}", ""])
    if not checks:
        lines.extend(["本次没有运行公开网页采集。", ""])
    lines.extend(["## 待核实线索", ""])
    for index, lead in enumerate(leads):
        draft = drafts.get(index)
        title = draft["headline"] if draft else lead["title"]
        lines.extend([f"### {escape(title)}", ""])
        if draft:
            for paragraph in draft["paragraphs"]:
                lines.extend([escape(paragraph), ""])
            lines.extend([f"原文摘录「{escape(draft['evidence'])}」", ""])
        elif lead.get("submitted") or lead["detail"] == "search_snippet":
            lines.extend([escape(lead["text"][:320]), ""])
        parts = [escape(lead["source"])]
        if published := lead.get("published_on"):
            parts.append(published)
        parts.append(LEAD_DETAIL_LABELS.get(lead["detail"], lead["detail"]))
        if index in excluded:
            parts.append(f"与 {excluded[index]} 入选新闻重复，已跳过")
        if index in candidates:
            parts.append("已进入候选池")
        if index in selected:
            parts.append("已进入本期草稿")
        if lead["url"]:
            parts.append(f"<{lead['url']}>")
        lines.extend([" · ".join(parts), ""])
    for problem in problems:
        lines.extend([escape(problem), ""])
    if not leads and not problems:
        lines.append("当前没有待核实条目。")
    return "\n".join(lines) + "\n"
