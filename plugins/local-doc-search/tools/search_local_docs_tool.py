# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""离线本地文档检索工具：在用户显式指定的目录内做 BM25 排序检索。

继承 ``openjiuwen.core.foundation.tool.Tool``，通过 ``ToolCard`` 声明能力。
纯标准库实现：不联网、不写文件、无三方依赖、无运行时对象注入。
"""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

DEFAULT_MAX_RESULTS = 10
DEFAULT_SNIPPET_CHARS = 220
DEFAULT_MAX_FILE_BYTES = 512 * 1024
DEFAULT_MAX_SCAN_FILES = 2000
DEFAULT_MAX_TOTAL_BYTES = 32 * 1024 * 1024
DEFAULT_EXCLUDE_DIRS = frozenset(
    {".git", "__pycache__", ".venv", "node_modules", ".idea", ".vscode", "dist", "build"}
)
DEFAULT_SUFFIXES = frozenset(
    {
        ".md", ".markdown", ".txt", ".rst", ".py", ".js", ".ts", ".tsx", ".jsx",
        ".java", ".go", ".rs", ".c", ".cc", ".cpp", ".h", ".hpp", ".sh", ".json",
        ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sql", ".html", ".htm", ".css",
        ".csv", ".log", ".tex", ".adoc",
    }
)
_WORD_RE = re.compile(r"[A-Za-z0-9_]+|[一-鿿]+")
_CJK_RE = re.compile(r"[一-鿿]")


def _tokenize(text: str) -> list[str]:
    """Split ASCII words and CJK text into retrieval tokens (lowercase)."""
    tokens: list[str] = []
    for raw in _WORD_RE.findall(text.lower()):
        if _CJK_RE.search(raw):
            # Chinese has no whitespace: unigrams + bigrams give useful recall
            # for both short queries and full phrases without a segmenter.
            tokens.extend(raw)
            if len(raw) >= 2:
                tokens.extend(raw[i:i + 2] for i in range(len(raw) - 1))
        else:
            tokens.append(raw)
    return tokens


class SearchLocalDocsTool(Tool):
    """在 doc_dir 下递归检索纯文本/代码文档，返回按 BM25 排序的命中片段。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="search_local_docs",
                name="search_local_docs",
                description=(
                    "离线本地文档检索工具：当用户要在本地文件/代码库/笔记目录中查找关键词、"
                    "定位某个配置项、找函数定义或检索知识库内容时调用。给定 doc_dir 与 query，"
                    "递归扫描目录并按 BM25 相关性返回带行号和上下文片段的命中结果；"
                    "纯本地只读，不联网、不写文件。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "doc_dir": {
                            "type": "string",
                            "description": "待检索的本地目录绝对路径（由用户明确提供）",
                        },
                        "query": {
                            "type": "string",
                            "description": "检索关键词或自然语言问题",
                        },
                        "max_results": {
                            "type": "integer",
                            "description": "最多返回的文件命中数，默认 10，范围 1-50",
                        },
                        "snippet_chars": {
                            "type": "integer",
                            "description": "每个命中片段的最大字符数，默认 220，范围 60-1000",
                        },
                        "suffixes": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "可选的文件扩展名白名单，如 ['.md', '.py']",
                        },
                    },
                    "required": ["doc_dir", "query"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        doc_dir = self._get(inputs, "doc_dir")
        query = self._get(inputs, "query")
        if not isinstance(doc_dir, str) or not doc_dir.strip():
            return {"success": False, "error": "缺少必填参数 doc_dir：请提供要检索的本地目录"}
        if not isinstance(query, str) or not query.strip():
            return {"success": False, "error": "缺少必填参数 query：请提供检索关键词"}

        root = Path(doc_dir).expanduser()
        if not root.is_absolute():
            return {"success": False, "error": "doc_dir 必须是绝对路径，避免误扫工作目录"}
        if not root.exists() or not root.is_dir():
            return {"success": False, "error": f"目录不存在或不是文件夹：{doc_dir}"}

        max_results = self._get(inputs, "max_results")
        snippet_chars = self._get(inputs, "snippet_chars")
        try:
            max_results_val = DEFAULT_MAX_RESULTS if max_results is None else int(max_results)
            snippet_chars_val = DEFAULT_SNIPPET_CHARS if snippet_chars is None else int(snippet_chars)
        except (TypeError, ValueError):
            return {"success": False, "error": "max_results 与 snippet_chars 必须是整数"}
        max_results_val = max(1, min(50, max_results_val))
        snippet_chars_val = max(60, min(1000, snippet_chars_val))

        suffixes = self._get(inputs, "suffixes")
        if suffixes is not None:
            if not isinstance(suffixes, list) or not suffixes or not all(
                isinstance(s, str) and s.strip() for s in suffixes
            ):
                return {"success": False, "error": "suffixes 必须是非空字符串数组，如 ['.md', '.py']"}
            allowed = {s.strip().lower() if s.strip().startswith(".") else "." + s.strip().lower()
                       for s in suffixes}
        else:
            allowed = DEFAULT_SUFFIXES

        q_tokens = list(dict.fromkeys(_tokenize(query)))
        if not q_tokens:
            return {"success": False, "error": "query 中没有可检索的词项"}

        scanned, docs, skipped, truncated = self._read_docs(root, allowed)
        if not docs:
            return {
                "success": True,
                "query": query,
                "doc_dir": str(root),
                "scanned_files": scanned,
                "skipped_files": skipped,
                "total_matches": 0,
                "results": [],
                "note": "目录内没有可读取的文本文件（已跳过二进制、超长与超限文件）",
            }

        scored = self._bm25(docs, q_tokens, snippet_chars_val)
        hits = scored[:max_results_val]
        result = {
            "success": True,
            "query": query,
            "doc_dir": str(root),
            "scanned_files": scanned,
            "skipped_files": skipped,
            "total_matches": len(scored),
            "results": hits,
        }
        if truncated:
            result["note"] = "已到达扫描预算（文件数或累计字节上限），仅基于已索引文件返回结果"
        return result

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)

    @staticmethod
    def _get(inputs: Any, key: str) -> Any:
        if isinstance(inputs, dict):
            return inputs.get(key)
        return getattr(inputs, key, None)

    @staticmethod
    def _read_docs(
        root: Path, allowed: set[str]
    ) -> tuple[int, list[dict[str, Any]], int, bool]:
        """Return (indexed_files, docs, skipped_files, truncated).

        scanned_files counts files actually read and indexed; candidates rejected
        by size / path / binary / decode / empty / byte-budget checks go to skipped.
        Uses lazy os.walk with directory pruning; stores only Counter(tokens) plus
        a short snippet per doc, never the full text or full token list.
        """
        docs: list[dict[str, Any]] = []
        scanned = 0
        skipped = 0
        total_bytes = 0
        truncated = False
        root_resolved = root.resolve()
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in DEFAULT_EXCLUDE_DIRS)
            for name in sorted(filenames):
                if scanned + skipped >= DEFAULT_MAX_SCAN_FILES or total_bytes >= DEFAULT_MAX_TOTAL_BYTES:
                    truncated = True
                    break
                path = Path(dirpath) / name
                if path.is_symlink():
                    skipped += 1
                    continue
                if not path.is_file():
                    continue
                if path.suffix.lower() not in allowed:
                    continue
                try:
                    size = path.stat().st_size
                    if size > DEFAULT_MAX_FILE_BYTES or total_bytes + size > DEFAULT_MAX_TOTAL_BYTES:
                        skipped += 1
                        truncated = total_bytes + size > DEFAULT_MAX_TOTAL_BYTES
                        continue
                    # Defense in depth: ensure target stays inside root
                    if root_resolved not in path.resolve().parents:
                        skipped += 1
                        continue
                    raw = path.read_bytes()
                    if b"\x00" in raw:
                        skipped += 1
                        continue
                    text = raw.decode("utf-8")
                except (OSError, UnicodeDecodeError):
                    skipped += 1
                    continue
                if not text.strip():
                    skipped += 1
                    continue
                tokens = _tokenize(text)
                if not tokens:
                    skipped += 1
                    continue
                total_bytes += size
                scanned += 1
                docs.append(
                    {
                        "path": str(path),
                        "tf": Counter(tokens),
                        "length": len(tokens),
                        "text": text,
                    }
                )
            if scanned + skipped >= DEFAULT_MAX_SCAN_FILES or total_bytes >= DEFAULT_MAX_TOTAL_BYTES:
                truncated = True
                break
        return scanned, docs, skipped, truncated

    @staticmethod
    def _bm25(
        docs: list[dict[str, Any]], q_tokens: list[str], snippet_chars: int
    ) -> list[dict[str, Any]]:
        n = len(docs)
        df: Counter[str] = Counter()
        for doc in docs:
            df.update(doc["tf"].keys())
        total_len = sum(doc["length"] for doc in docs)
        avgdl = total_len / n if n else 0.0
        k1, b = 1.5, 0.75

        scored: list[dict[str, Any]] = []
        for doc in docs:
            tf = doc["tf"]
            dl = doc["length"]
            score = 0.0
            for term in q_tokens:
                freq = tf.get(term, 0)
                if not freq:
                    continue
                idf = math.log(1.0 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * dl / avgdl))
            if score <= 0:
                continue
            line_no, snippet = SearchLocalDocsTool._best_snippet(doc["text"], q_tokens, snippet_chars)
            # Drop full text immediately after extracting the snippet so results
            # do not retain the corpus in memory.
            scored.append(
                {
                    "path": doc["path"],
                    "_raw_score": score,
                    "score": round(score, 6),
                    "line": line_no,
                    "snippet": snippet,
                }
            )
        for doc in docs:
            doc["text"] = ""
        scored.sort(key=lambda h: (-h["_raw_score"], h["path"]))
        for hit in scored:
            del hit["_raw_score"]
        return scored

    @staticmethod
    def _best_snippet(text: str, q_tokens: list[str], snippet_chars: int) -> tuple[int, str]:
        lines = text.splitlines()
        best_idx = 0
        best_hits = -1
        for idx, line in enumerate(lines):
            low = line.lower()
            hits = sum(1 for t in q_tokens if t in low)
            if hits > best_hits:
                best_hits = hits
                best_idx = idx
                if hits >= len(q_tokens):
                    break
        start = max(0, best_idx - 1)
        end = min(len(lines), best_idx + 4)
        chunks = [f"{i + 1}: {lines[i]}" for i in range(start, end)]
        snippet = "\n".join(chunks)
        if len(snippet) > snippet_chars:
            snippet = snippet[:snippet_chars].rstrip() + "…"
        return best_idx + 1, snippet
