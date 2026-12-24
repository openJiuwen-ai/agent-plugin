# Deployment Specification

## Health Checks

All services must expose a readiness endpoint returning HTTP 200 only when
downstream storage is reachable.

## Rollback Policy

Rollback steps must preserve audit records and emit a structured event.
