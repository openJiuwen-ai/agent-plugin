# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""会议记录整理工具：把原始记录确定性分类为议题、决议、待办并生成 Markdown 纪要。

继承 ``openjiuwen.core.foundation.tool.Tool``，通过 ``ToolCard`` 声明能力。
纯标准库实现：不联网、不写文件、无三方依赖、无运行时对象注入。
"""

from __future__ import annotations

import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_INPUT_CHARS = 200_000
MAX_TITLE_CHARS = 120
MAX_ITEMS_PER_SECTION = 50
MAX_TOPIC_CHARS = 80

_TOPIC_RE = re.compile(r"^(?:#+\s+|(?:议题|主题|topic)[：:]\s*)+", re.I)
_DECISION_RE = re.compile(
    r"(?:确定|决议|决定|已定|达成一致|一致通过|评审通过|通过决议|"
    r"\bconfirmed\b|\bdecided\b|\bagree(?:d)?\s+to\b|\bresolved\b)",
    re.I,
)
# Negation / provisional markers are checked ONLY in the text preceding the
# first decision keyword, so "未确定" is rejected while "确定未通过评审的模块"
# stays a valid decision (its negation modifies a later clause).
_DECISION_NEG_ZH_RE = re.compile(
    r"(?:尚未|未能|无法|没有?|不能|不会|不|未|待[^，,。；;\s]{0,4}|是否|能否|拟|非)\s*$"
)
_DECISION_NEG_EN = re.compile(
    r"\b(?:not|never|no|without|pending|tbd|to\s+be|will\s+be|"
    r"didn't|doesn't|won't|can't|cannot|unconfirmed|undecided|yet)\b",
    re.I,
)
_DECISION_PROVISIONAL = re.compile(
    r"\b(?:undecided|pending|tbd|to\s+be\s+confirmed)\b|[?？]\s*$",
    re.I,
)
# Narrow post-keyword negation: "决定未通过" / "确定未获批准" / "已定方案未通过评审"
# are rejected decisions, while "确定未通过评审的模块已返工" keeps its positive
# meaning (its 通过 modifies a later clause, and no approval verb follows).
_DECISION_POST_NEG_RE = re.compile(
    r"(?:决议|决定|提案|方案|结论)\s*(?:未|没有|未能|不)\s*(?:通过|获通过|获批|批准|获批准)"
    r"|确定\s*(?:未|没有|未能|不)\s*(?:获通过|获批|批准|获批准)"
)
# English placeholder clauses after an owner label ("to be assigned", "TBD")
# must never become a fabricated owner name.
_OWNER_PLACEHOLDER_EN = re.compile(
    r"^(?:to(?:\s+be)?|tbd|tba|unassigned|unknown|none|n/?a)\b",
    re.I,
)
_ACTION_RE = re.compile(
    r"(?:TODO|FIXME|待办|待确认|跟进|负责|需要|action\s*item|follow[- ]?up|owner|"
    r"\bwill\s+[a-z]+\b)",
    re.I,
)
# Owner is extracted ONLY from explicit labels (负责人：/ owner: / @).
# Guessing from free text like "由X负责" or "X负责" is inherently ambiguous
# in Chinese (time words, nouns and verbs all fit the pattern) and would
# fabricate owners, violating the "never invent" contract.
# No re.I: a second ASCII word is accepted only as a capitalized surname,
# so "owner: bob will fix" yields "bob" instead of "bob will".
# The Chinese branch stops right before any predicate verb, so "@王小明负责联调"
# yields "王小明" instead of swallowing "负".
_OWNER_PREDICATES = (
    "负责", "需要", "应该", "必须", "尽快", "及时", "确认", "提交", "完成",
    "安排", "跟进", "讨论", "建议", "可以", "联调", "审批", "审核", "复核",
    "参加", "同步", "更新", "编写", "提供", "说明", "指出", "联系", "确定",
)
_OWNER_LABEL_RE = re.compile(
    r"(?:负责人\s*(?:[：:]|(?:是|为))|[Oo]wner\s*[：:]|@)\s*"
    r"([一-鿿]{1,4}?(?=" + "|".join(_OWNER_PREDICATES)
    + r"|[\s，,。；;、：:]|$)"
    r"|[A-Za-z][A-Za-z0-9_.\-]{0,20}(?:\s+[A-Z][a-z]{1,20})?\.?)"
)
_OWNER_GROUPS = frozenset(
    {"所有人", "全体成员", "全体", "大家", "here", "channel", "all",
     "everyone", "team", "everybody", "someone", "anyone"}
)
_OWNER_STOPWORDS = frozenset(
    {
        "由于", "需要", "应该", "必须", "尽快", "及时", "大家", "我们",
        "根据", "确认", "完成", "提交", "安排", "跟进", "讨论", "确定",
        "建议", "可以", "本周", "明天", "今天", "项目", "说明", "理由",
        "自由", "缘由", "由此", "经由", "由来", "由衷", "负责", "of",
        "the", "an",
    }
)
_OWNER_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,}")
_CJK_DUE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}|下?周[一二三四五六日天]|今天|明天|后天|"
    r"\d{1,2}[月/\-]\d{1,2}日?)"
    r"(?:之前|前)(?:完成|提交|交付|截止)?"
)
# Scoped (?i:...) on the prefix only: "By Friday" works, while weekday/month
# names stay capitalized so "by 3 items" is never treated as a due date.
_EN_DUE_RE = re.compile(
    r"\b(?i:by|before|due)\s+((?:next\s+)?(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*|"
    r"\d{4}-\d{2}-\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2})\b"
)
_BULLET_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)、](?!\d))\s*\[[ xX]\]\s*|^\s*(?:[-*+•]|\d+[.)、](?!\d))\s+")
_CHECKBOX_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)、](?!\d))?\s*\[[ xX]\]\s*")


class DigestMeetingNotesTool(Tool):
    """将原始会议记录/聊天纪要整理为带原文行号的 Markdown 结构化纪要。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="digest_meeting_notes",
                name="digest_meeting_notes",
                description=(
                    "会议纪要整理工具：当用户给出一段会议记录、站会笔记或讨论聊天记录，"
                    "希望整理成结构化纪要、提取待办/决议/议题时调用。给定 notes 文本，"
                    "按确定性规则分类并返回 Markdown 纪要及带原文行号的分类明细；"
                    "纯本地只读，不联网、不写文件、不臆造未出现的内容。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "notes": {
                            "type": "string",
                            "description": "原始会议记录或聊天纪要文本",
                        },
                        "title": {
                            "type": "string",
                            "description": "可选纪要标题，默认「会议纪要」",
                        },
                        "max_items": {
                            "type": "integer",
                            "description": "每个分类最多保留条数，默认 50，范围 1-100",
                        },
                    },
                    "required": ["notes"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        notes = self._get(inputs, "notes")
        if not isinstance(notes, str) or not notes.strip():
            return {"success": False, "error": "缺少必填参数 notes：请提供会议记录文本"}
        if len(notes) > MAX_INPUT_CHARS:
            return {
                "success": False,
                "error": f"notes 超过 {MAX_INPUT_CHARS} 字符上限，请分段传入",
            }

        title = self._get(inputs, "title")
        if title is None:
            title = "会议纪要"
        elif not isinstance(title, str) or not title.strip():
            return {"success": False, "error": "title 必须是非空字符串"}
        # Prevent a title from injecting fake Markdown headings or source references.
        title = title[:MAX_TITLE_CHARS]
        title = re.sub(r"[#\[\]`>|]", "", " ".join(title.split())).strip()
        # Fall back when sanitization leaves only punctuation / whitespace.
        if not any(ch.isalnum() for ch in title):
            title = "会议纪要"

        max_items = self._get(inputs, "max_items")
        try:
            max_items_val = MAX_ITEMS_PER_SECTION if max_items is None else int(max_items)
        except (TypeError, ValueError, OverflowError):
            return {"success": False, "error": "max_items 必须是整数"}
        max_items_val = max(1, min(100, max_items_val))

        topics, decisions, actions, others, truncated = self._classify(notes, max_items_val)
        markdown = self._render(title, topics, decisions, actions, others, truncated)
        return {
            "success": True,
            "title": title,
            "markdown": markdown,
            "counts": {
                "topics": len(topics),
                "decisions": len(decisions),
                "actions": len(actions),
                "other_lines": others,
                "truncated_lines": truncated,
            },
            "items": {
                "topics": topics,
                "decisions": decisions,
                "actions": actions,
            },
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)

    @staticmethod
    def _get(inputs: Any, key: str) -> Any:
        if isinstance(inputs, dict):
            return inputs.get(key)
        return getattr(inputs, key, None)

    @staticmethod
    def _extract_owner(content: str) -> str | None:
        """Extract an owner only from an explicit label; never guess from prose."""
        masked = _OWNER_EMAIL_RE.sub(" ", content) if "@" in content else content
        match = _OWNER_LABEL_RE.search(masked)
        if match is None:
            return None
        name = match.group(1)
        # Cut only at whole predicate verbs, so "@张三负责联调" -> "张三"
        # while real names containing 建/安/时/定 stay intact.
        for index in range(len(name)):
            if name.startswith(_OWNER_PREDICATES, index):
                name = name[:index]
                break
        name = name.strip("，,。；;、：: 是为. ")
        lower = name.lower()
        if (len(name) < 2 or lower in _OWNER_STOPWORDS
                or lower in _OWNER_GROUPS or lower in ("tbd", "待定", "未定")
                or _OWNER_PLACEHOLDER_EN.match(name)):
            return None
        if any(stop in name for stop in ("需要", "由于", "应该", "必须", "尽快", "及时")):
            return None
        return name

    @staticmethod
    def _is_negated_decision(content: str) -> bool:
        """Reject negated / provisional decisions without misclassifying later clauses."""
        match = _DECISION_RE.search(content)
        if match is None:
            return True
        prefix = content[:match.start()]
        if _DECISION_NEG_ZH_RE.search(prefix) or _DECISION_NEG_EN.search(prefix):
            return True
        if _DECISION_POST_NEG_RE.search(content):
            return True
        return bool(_DECISION_PROVISIONAL.search(content))

    @staticmethod
    def _classify(
        notes: str, max_items: int
    ) -> tuple[list[dict], list[dict], list[dict], int, int]:
        topics: list[dict] = []
        decisions: list[dict] = []
        actions: list[dict] = []
        others = 0
        truncated = 0
        for idx, raw_line in enumerate(notes.splitlines(), start=1):
            line = raw_line.strip()
            if not line:
                continue
            content = _BULLET_RE.sub("", line).strip()
            if not content:
                # Empty checkbox / bare bullet still came from a non-blank source
                # line, so count it in the honest "not classified" footer.
                others += 1
                continue
            item = {"line": idx, "text": content}
            if not _CHECKBOX_RE.match(line) and _TOPIC_RE.match(content):
                heading_text = _TOPIC_RE.sub("", content).strip()
                if not heading_text:
                    others += 1
                    continue
                if len(heading_text) <= MAX_TOPIC_CHARS:
                    if len(topics) < max_items:
                        topics.append({"line": idx, "text": heading_text})
                    else:
                        truncated += 1
                    continue
                # Overlong topic heading falls through to action/decision checks.
            if _CHECKBOX_RE.match(line) or _ACTION_RE.search(content):
                if len(actions) < max_items:
                    item["owner"] = DigestMeetingNotesTool._extract_owner(content)
                    cjk_due = _CJK_DUE_RE.search(content)
                    en_due = _EN_DUE_RE.search(content)
                    item["due"] = (cjk_due.group(1) if cjk_due else
                                   (en_due.group(1) if en_due else None))
                    actions.append(item)
                else:
                    truncated += 1
                continue
            if _DECISION_RE.search(content) and not DigestMeetingNotesTool._is_negated_decision(content):
                if len(decisions) < max_items:
                    decisions.append(item)
                else:
                    truncated += 1
                continue
            others += 1
        return topics, decisions, actions, others, truncated

    @staticmethod
    def _render(
        title: str, topics: list[dict], decisions: list[dict], actions: list[dict],
        others: int, truncated: int = 0,
    ) -> str:
        lines = [f"# {title}", ""]
        for heading, items in (
            ("议题", topics),
            ("决议", decisions),
            ("待办", actions),
        ):
            lines.append(f"## {heading}")
            if not items:
                lines.append("- （未从原文中识别到）")
            else:
                for item in items:
                    suffix = ""
                    if heading == "待办":
                        meta = []
                        if item.get("owner"):
                            meta.append(f"负责人：{item['owner']}")
                        if item.get("due"):
                            meta.append(f"期限：{item['due']}")
                        if meta:
                            suffix = "（" + "，".join(meta) + "）"
                    lines.append(f"- {item['text']}{suffix} [原文第 {item['line']} 行]")
            lines.append("")
        lines.append("> 本纪要由确定性规则整理，仅包含原文出现的内容；未进入三段的行数："
                     f"{others}；因单类上限截断：{truncated}。")
        return "\n".join(lines)
