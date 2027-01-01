# The commands you need, in the order you need them. `make` alone lists them.
.DEFAULT_GOAL := help

help:      ## List the commands
	@grep -E '^[a-z-]+: .*##' $(MAKEFILE_LIST) | sed 's/:.*## /|/' | column -t -s '|'

setup:     ## Install the Python and web libraries
	uv sync --all-groups
	cd web && npm ci && npx playwright install chromium-headless-shell

data:      ## Download September and October 2026 (about 53 MB)
	uv run bike-finder-download 2026-09 2026-10

prepare:   ## Clean the data, by running notebook 1 (about 2 minutes)
	JUPYTER_PREFER_ENV_PATH=1 uv run --all-groups jupyter nbconvert --to notebook --execute --stdout \
		--ExecutePreprocessor.kernel_name=python3 notebooks/01_explore_bike_stations.ipynb > /dev/null

train:     ## Train both models (about 15 minutes)
	uv run --all-groups python -m bike_finder.train lightgbm
	uv run --all-groups python -m bike_finder.train arrivals
	uv run --all-groups python -m bike_finder.train lightgbm --final
	uv run --all-groups python -m bike_finder.train arrivals --final

up:        ## Start everything: the app is then at http://localhost:8065
	mkdir -p data/live data/models/next
	docker compose up -d --build --wait
	@$(MAKE) studio

studio:    ## Start only Dagster and MLflow, for example after a restart of the computer
	uv run --all-groups python scripts/studio.py start

status:    ## What every service did last
	@curl -s http://localhost:8065/api/pipeline | python3 -m json.tool

test:      ## Check the code style and run all tests
	uv run --all-groups ruff check src tests scripts
	uv run --all-groups ruff format --check src tests scripts
	uv run --all-groups pytest
	cd web && npm run check && npm test && npm run e2e

dev:       ## Work on the web app: it reloads at http://localhost:5190 while you type
	cd web && npm run dev

types:     ## After a change in the API: update the web app's types
	uv run --all-groups python -m bike_finder.api > web/openapi.json
	cd web && npm run types

rehearse:  ## Practise a retraining on October, without touching the live models
	uv run --all-groups python scripts/rehearse.py

cluster:   ## Start a second copy in a small Kubernetes cluster: http://localhost:8075
	uv run python scripts/cluster.py start

release:   ## Bring your changes to the cluster. A version that does not work is taken back
	uv run python scripts/cluster.py release

drill:     ## Break things in the cluster on purpose, and see if visitors notice
	uv run python scripts/drill.py

cluster-stop: ## Pause the cluster. The data stays, and `make cluster` continues
	uv run python scripts/cluster.py stop

down:      ## Stop everything. The data stays.
	uv run --all-groups python scripts/studio.py stop
	docker compose down

.PHONY: help setup data prepare train up studio status test dev types rehearse cluster release drill cluster-stop down
