# Auto model routing

Build with python extensions/model-routing/build.py at repository root.
Install dist/model-routing-1.0.0.zip only on an agentserver implementing
model.before_bind v1, ops.model.list() and staged ops.model.select(model_id, reason).
The host must opt in and authorize the target. Classification stays local.
Only complete, text-only Auto tasks scoring at least 40 can propose the configured target.
No model calls, credentials, history or remote endpoints are required.

Run python -m pytest -q extensions/model-routing/tests from the repository root.
The Swarm integration suite also exercises Runtime publication and removal using this ZIP.

## Routing configuration

Edit `package/config.json` before building, then install the rebuilt ZIP and reload
the extension. The shipped value is `{"target_model": "GLM-5.3"}`. The extension
reads it once when created. Missing, invalid or blank configuration disables
recommendations. Names match case-insensitively, without prefix matching.
If the enabled catalog has zero or multiple matches, or the target is already
the baseline, the plugin makes no recommendation.

## Decision logs

Search the worker INFO log for `[ModelRouting]`. Each handler invocation reports
session, baseline ID, configured target, score and threshold when evaluated,
selection status when attempted, reason, result and elapsed milliseconds.
`ack` acknowledges a staged proposal. Only the host can authorize and bind it.
Check the model call log for the actual model. Requests bypassing the event
produce no plugin decision log.
