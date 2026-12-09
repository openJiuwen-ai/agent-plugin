---
name: evoscientist-research
description: "Use EvoScientist for DeepResearch 多智能体协作自进化 and 主动自进化科研任务. Use when a user wants an evidence-backed research or experiment run delegated to EvoScientist, to reuse experience across runs, or to configure proactive follow-ups for an existing research project."
---

# EvoScientist research

Use the user's research project as the EvoScientist workspace across runs. Resolve the bundled script relative to this SKILL.md. Check `EvoSci --help` for `--prompt-file`, `--workdir`, `--output-format` and `--no-auto-mode`. Configure the upstream CLI and its model first if it is unavailable. Search and experimental execution use the tools available in that installation.

## DeepResearch 多智能体协作自进化

1. Write a UTF-8 research brief in the project. Include the question, supplied sources or datasets, constraints, output paths, and what would count as evidence. For example, to compare retrieval methods ask for a source per claim, a baseline on the same split, and the conditions under which the result changes.
2. In the brief, ask the research team to assign work according to need. The planner defines stages and success criteria, the researcher gathers sources, and the engineering and analysis roles run and check experiments as appropriate. Ask the planner to reflect on observed failures and revise the plan. Ask the writer to identify unsupported claims in the final report.
3. Run the bundled adapter from a shell, substituting the actual file and directory paths. `--criteria` takes an optional UTF-8 checklist for the upstream rubric grader.

```sh
python "/path/to/plugin/skills/evoscientist-research/scripts/run_research.py" \
  --workspace "/path/to/project" \
  --brief "/path/to/project/research-brief.md" \
  --criteria "/path/to/project/acceptance.md"
```

4. Read the JSON result. `agents_started` lists only roles observed in delegation events. `response` is the upstream final response. Verify the cited sources and files named in it before reporting conclusions. A finished process alone does not establish that the evidence supports the claim. On `needs_input`, relay the question or pending action and continue in EvoScientist's interactive interface. On `not_verified`, report the last rubric result and remaining work. On failure or a truncated stream, report the error and preserve any work already present in the project.

## 主动自进化科研智能体 EvoScientist

1. Open the same project in EvoScientist (`EvoSci --workdir "/path/to/project"`). Use the experiment record to separate reusable procedures from unverified hypotheses. For a new research cycle, ask the research team to consult relevant project memory and recheck whether the earlier result still applies.
2. In an EvoScientist session, use `/autoskills status` to inspect the configuration and `/autoskills review [<id>]` to browse existing proposals. To request new proposals for review, select `/autoskills mode review` and use `/autoskills run`. Once the researcher selects a proposal, `/autoskills approve <id> workspace` installs it for this project. `/autoskills on` and `/autoskills off` control periodic synthesis when requested.
3. For proactive messages, use a configured messaging channel served by `EvoSci serve` with a reachable dev server and `gateway_backend_serve: langgraph_server`. Enter `/proactive on` in the particular conversation to arm it, `/proactive` to check its state, and `/proactive off` to stop. The gate checks new information, inactivity and quiet hours. If eligible, a tool-free shadow turn evaluates whether a message is useful. A suggestion can lead to a new research task when the researcher takes it up.
4. Report precisely what happened: e.g. “proposal awaiting review”, “workspace skill approved”, or “conversation armed”. The one-shot adapter does not start background services, change schedules, or send channel messages.

[CLI event format](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/docs/guides/stream-json.md) · [Rubric grading](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/docs/guides/rubric.md) · [AutoSkills commands](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/commands/implementation/autoskills.py) · [Proactive command](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/commands/implementation/proactive.py)
