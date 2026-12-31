# JiuwenSwarm Agent Plugin (English)

Official plugin collection repository for **JiuwenSwarm** — the content source for
Hub marketplace assets of type `agent-plugin`. Each plugin package bundles
capability extensions for agents: **skills** (guidance), **tools** (execution) and
**rails** (lifecycle hooks).

## What's inside

| Directory | Purpose |
| --- | --- |
| `plugins/` | Plugin packages (flat, one package per directory; contents ship 1:1 to users) |
| `templates/plugin-template/` | Scaffold template consumed by `scripts/init.py` |
| `scripts/` | Toolchain: `init` / `validate` (L0/L1/L2) / `catalog` / `build` / `publish` / `sync_builtin` |
| `catalog/catalog.json` | Generated catalog (lockfile-style, do not edit by hand) |
| `docs/` | Plugin spec, publishing guide, repo design docs |
| `tests/` | Toolchain unit tests + per-plugin behavior tests (not shipped) |

## WorkSwarm desktop extension

[Token Insights](./extensions/token-insights/) shows local token usage by business, project, model and session. Run `python extensions/token-insights/build.py` to build the ZIP. Import it under **My Extensions** in WorkSwarm and select **Tokens** in the sidebar.

## WorkSwarm system extensions

[Team TTSE](./extensions/team-ttse/package/README_EN.md) learns separate leader and member lessons after a team round is accepted and exposes read-only lookup. Run `python extensions/team-ttse/build.py` to build the system plugin ZIP. The host must support team completion events, trajectory access and team grants.

## Quick start

```bash
python scripts/init.py my-plugin --skill usage-guide --tool counter
# fill manifest.json / README.md / components (remove every [TODO]), then:
python scripts/validate.py --only my-plugin
python scripts/catalog.py
```

See [README.md](./README.md) (Chinese) for the full guide,
[docs/plugin-spec.md](./docs/plugin-spec.md) for the package specification.

## License

[Apache-2.0](./LICENSE) © Huawei Technologies Co., Ltd.
