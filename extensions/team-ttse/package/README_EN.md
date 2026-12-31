# Team TTSE 1.0.1

[中文](README.md)

## Installation

Use matching JiuwenSwarm and Agent Core builds with `team.completed`, `ops.team.trajectory` and AgentServer team grants. Check the Core import path in the running Worker. A ZIP alone cannot add host interfaces to an older release.

Run `python extensions/team-ttse/build.py` from the agent-plugin repository root. Install `dist/team-ttse-1.0.1.zip` in System Plugins and confirm that version 1.0.1 is active. Native Team leaders and members use the package automatically.

## Verification

1. Ask the leader to delegate two tasks that require tools, such as parsing an irregular local CSV and independently checking the totals.
2. Wait for all tasks and mandatory reviews to finish. Members can keep working after an interim leader response. Background induction starts after the round closes and may find no reusable rules.
3. Start a fresh Team session with another file. Inspect each actor's `ttse_consult` call, returned FACT and TIP entries, and subsequent actions. Supply a catalog ID or `all` as `category` and a description as `query`.
4. Use System Plugins to disable, enable, reload or uninstall. Disabling and uninstalling revoke guidance, dynamic attachments and consultation for new requests, and cancel pending jobs for the package generation. Existing history and shared knowledge remain.

## Configuration and data

The three flags in `config.json` default to true. Rebuild and reinstall after changes. Turn off `inject_enabled` to remove guidance, the catalog and the read-only tool. Turn off `evolve_enabled` to stop induction and associated maintenance. Turn off `dream_enabled` to stop automatic maintenance from this package. Single-agent TTSE and memory settings remain independent.

Work teams share `.ttse/work/bank.json` with Work agents in the tenant's agent workspace. Code teams share `.ttse/code/bank.json` with Code agents. Enable learning only for tasks suitable for sharing within that profile. The host supplies the model and optional embedding provider. Check retrieved advice against current inputs.

Leader and member induction use separate modules and model clients. Members run in sequence. Each round counts once toward maintenance. The plugin skips recently completed rounds on redelivery. After a reload, Core checks each actor’s stored receipt before running the induction model.

For missing records, check round acceptance, current tasks, complete traces, privacy settings and model responses. Hidden direct messages suppress trajectory access for the round. Cancelled work, missing evidence and duplicate rules can result in no new entries. Existing rules may receive a count increment.
