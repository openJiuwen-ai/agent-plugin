# OfficeAce session preparation policy

`officeace.session-prepare` 1.0.0 is a stateless AgentServer channel policy. It uses the Python standard library and holds no session instances.

## Enable preparation

1. Deploy a host that supports `session.prepare`. The minimum host version in the manifest alone does not guarantee support.
2. Install and enable the package. Desktop users need no host configuration or source changes.
3. Send `session.prepare` before the first chat turn. The policy only checks the channel. The trusted entry point and host remain responsible for authentication and authorization.

## Event contract

The USER handler matches `{"method": "session.prepare"}` on `request.method`. OfficeAce relay identifies its channel as `officeclaw`, a wire value that does not follow the product name. The handler calls `next_handler(event)` for other channels. For this channel it returns the following decision.

```python
return {"value": {"allow_prepare": True}}
```

Assign one trusted decision maker per channel. Without a valid grant, a missing, unavailable or timed-out policy leaves the request at `accepted=false` and `status="disabled"`. Chat can proceed independently. The host owns validation, queueing, first-turn reuse and unused instance cleanup.

## Disabling and updating

Disabling or uninstalling this package stops new grants from it. The host continues to manage queued jobs.

Uninstall any earlier development build, including one with the former package ID `officeclaw.session-prepare`, before installing this ZIP.

## Packaging

From the repository root (standard library only):

```sh
python extensions/officeace-session-prepare/build.py
```

Produces `dist/officeace.session-prepare-1.0.0.zip` containing `manifest.json` and `extension.py` at the archive root.

## Offline Tests

```sh
python -m pytest tests/plugins/officeace-session-prepare
```
