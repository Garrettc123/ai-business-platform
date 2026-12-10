# Garcar AI Monorepo

This repository brings together seven formerly separate repositories. Each one lives under `projects/` with its full git history. You can trace any file back to the original commits with `git log --follow projects/<name>/<path>`.

| Project | What it is | Stack | Checks |
|---|---|---|---|
| [`projects/ai-business-platform`](projects/ai-business-platform) | "Tree of Life" enterprise AI business platform (API, backend, k8s) | Python / FastAPI | syntax |
| [`projects/ai-agent-platform`](projects/ai-agent-platform) | Conversational multi-agent orchestration platform | Python / FastAPI | syntax |
| [`projects/aan-autonomous-agent-network`](projects/aan-autonomous-agent-network) | Autonomous Agent Network (placeholder: license and revenue contract only) | — | — |
| [`projects/ai-business-automation-tree`](projects/ai-business-automation-tree) | Async multi-agent business automation tree | Python / asyncio | 100 tests |
| [`projects/ai-co-founder`](projects/ai-co-founder) | AI co-founder web app | Vite / React / TS / shadcn | build + vitest |
| [`projects/ai-infrastructure-architect-master`](projects/ai-infrastructure-architect-master) | Infrastructure brain: agents, Terraform, k8s, orchestration | Python / Terraform | syntax |
| [`projects/ai-swarm-crypto-bounty-system`](projects/ai-swarm-crypto-bounty-system) | Read-only bug-bounty discovery and triage | Python | 117 tests |

## Quick start

```bash
make list              # list projects
make test              # run every project's checks
make test-bounty       # one project at a time
make test-automation
make test-cofounder
make build-cofounder
```

Each project keeps its own README, Dockerfile, compose file, requirements and deploy configuration. To run or deploy a project, `cd projects/<name>` and follow its README.

## CI

`.github/workflows/monorepo-ci.yml` runs on every push and pull request:

- byte-compiles all of the Python projects
- runs the bounty-system and automation-tree test suites
- builds and tests the co-founder frontend

GitHub only runs workflows from the root `.github/workflows/`. Each project's original workflows are kept in `projects/<name>/.github/workflows/` for reference, but they no longer run. Those include the auto-heal, failover-deploy and bounty-scan jobs. To bring one back, copy it to the root workflows folder and update its paths: add `working-directory: projects/<name>` and adjust its `paths:` filters.

## Revenue system contract

Every project includes `GARCAR_REVENUE_SYSTEM.md`, which links it to the central Garcar revenue OS (`Garrettc123/garcar-revenue-os`). The policies in that file apply across the whole monorepo.
