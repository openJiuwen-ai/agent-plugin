---
name: evoscientist-research
description: "Run EvoScientist DeepResearch 多智能体协作自进化 when a user wants specialists to investigate a research question, revise experiments from observed results, or verify a report against a rubric."
---

# EvoScientist research

Use the research project containing the brief and experiment artifacts as the EvoScientist workspace. Resolve the bundled script relative to this SKILL.md. Check `EvoSci --help` for `--prompt-file`, `--workdir`, `--output-format` and `--no-auto-mode`. Configure the upstream CLI and its model first if it is unavailable. Search and experimental execution use the tools available in that installation.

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

[CLI event format](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/docs/guides/stream-json.md) · [Rubric grading](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/docs/guides/rubric.md)
