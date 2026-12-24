# Monorepo task runner. Each project still owns its own tooling under projects/<name>.
PY ?= python3
PROJECTS := ai-business-platform ai-agent-platform aan-autonomous-agent-network \
            ai-business-automation-tree ai-co-founder ai-infrastructure-architect-master \
            ai-swarm-crypto-bounty-system revenue-proof-os

.PHONY: help list test test-bounty test-automation test-cofounder build-cofounder compile-check test-revenue-os

help: ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-18s %s\n",$$1,$$2}'

list: ## List the projects in this monorepo
	@for p in $(PROJECTS); do echo "projects/$$p"; done

test: compile-check test-bounty test-automation test-cofounder test-revenue-os ## Run every project's checks

compile-check: ## Byte-compile all Python projects (syntax check)
	$(PY) -m compileall -q projects/ai-business-platform projects/ai-agent-platform \
	  projects/ai-infrastructure-architect-master projects/ai-business-automation-tree \
	  projects/ai-swarm-crypto-bounty-system projects/revenue-proof-os

test-bounty: ## Tests for ai-swarm-crypto-bounty-system
	cd projects/ai-swarm-crypto-bounty-system && $(PY) -m pip install -q -r requirements.txt pytest && $(PY) -m pytest -q

test-automation: ## Tests for ai-business-automation-tree
	cd projects/ai-business-automation-tree && $(PY) -m pip install -q pytest pytest-asyncio pytest-mock fastapi uvicorn pydantic requests aiohttp python-dotenv pyyaml httpx && $(PY) -m pytest -q

test-cofounder: ## Tests for ai-co-founder (frontend)
	cd projects/ai-co-founder && npm ci --no-audit --no-fund && npm test

build-cofounder: ## Production build of ai-co-founder
	cd projects/ai-co-founder && npm ci --no-audit --no-fund && npm run build

test-revenue-os: ## Tests and lint for revenue-proof-os (the software is standard library only)
	cd projects/revenue-proof-os && $(PY) -m pip install -q pytest flake8 && $(PY) -m pytest -q && $(PY) -m flake8 .
