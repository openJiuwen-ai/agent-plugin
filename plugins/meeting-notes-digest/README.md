# 会议记录整理（Meeting Notes Digest）

把杂乱的会议记录、站会笔记或讨论聊天记录整理为结构化 Markdown 纪要，提取议题、决议与待办并保留原文行号；纯本地确定性生成，不联网、不写文件、零依赖。

## English

Turn raw meeting notes or chat logs into a structured Markdown digest with topics, decisions and action items, each linked to its source line number. Deterministic, offline and dependency-free.

## 核心能力

- **三段式结构化**：按议题 / 决议 / 待办归类，输出可直接归档的 Markdown 纪要。
- **可溯源**：每条记录附 `[原文第 N 行]`，待办额外提取负责人与期限（仅在原文出现时）。
- **诚实降级**：输入缺失、超长或参数类型错误时返回明确 `error`；识别不到的类别显示「未从原文中识别到」，并报告未分类行数，不臆造内容。
- **纯本地只读**：纯标准库实现，不联网、不写盘、不起子进程、无三方依赖。

## 组件

| 组件 | 名称 | 职责 |
| --- | --- | --- |
| Skill | `meeting-notes-digest` | 引导用户提供原始记录，规定按工具真实返回值呈现并逐条核对行号 |
| Tool | `DigestMeetingNotesTool` (`digest_meeting_notes`) | 确定性分类与 Markdown 渲染；无参构造，只读 |

工作流：用户提供 `notes` → Skill 指导调用 `digest_meeting_notes` → Tool 返回 `markdown` / `counts` / `items` → 呈现纪要并说明未分类行数。

## 典型用法

```json
{"notes": "1. 确定下周三前完成插件热加载联调\n2. 张三负责补充回归测试\nTODO: 更新 catalog.json", "title": "联调周会"}
```

可选参数：`title`（默认「会议纪要」）、`max_items`（1-100，默认 50）。输入上限 200,000 字符。

## 安全边界

- 仅只读，不调用网络、不启动子进程、不写任何文件。
- 全部通过 `docs/review-checklist.md` 可执行代码安全项与 `scripts/validate.py` L0/L1 静态校验。

## 开发参考

- 插件包规范见仓库 [docs/plugin-spec.md](../../docs/plugin-spec.md)。
