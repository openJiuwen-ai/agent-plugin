# 图像生成演示文稿 · Nano Banana

从逐页提纲生成幻灯片图像，在本地预览中收集修改意见，按页重绘并导出 PowerPoint。

Generate slide images, collect per-slide feedback in a local viewer, revise selected slides and export a PowerPoint deck.

## 工作流

逐页提纲 → 图像生成 → 浏览器反馈 → 按页修改 → PPTX

## 使用

本地安装时，将完整的 `nano-banana/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“把这个提纲做成图像式演示文稿。”

Install and enable the plugin in JiuwenSwarm. Example: “Turn this outline into an image-based deck.”

运行说明见 [SKILL.md](./skills/nano-banana/SKILL.md)。

Set GOOGLE_API_KEY or GEMINI_API_KEY for Gemini, or ATLASCLOUD_API_KEY for the optional Atlas provider. The review viewer runs on localhost.

Install the skill dependencies in the Python environment used by the agent. From the plugin directory:

```sh
python -m pip install -r skills/nano-banana/requirements.txt
```

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/nano-banana/](./skills/nano-banana/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, nano-banana 1.0.2](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/nano-banana). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
