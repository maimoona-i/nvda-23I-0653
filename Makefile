PYTHON ?= python3

.PHONY: all data extract validate test train service mock-api dvc-setup modal-deploy modal-deploy-replay modal-stop modal-logs

all: data test

data: extract validate

extract:
	$(PYTHON) -m src.data_pipeline extract

validate: extract
	$(PYTHON) -m src.data_pipeline validate

test:
	$(PYTHON) -m pytest -q

train:
	$(PYTHON) -m src.ml_pipeline --snapshot all

mock-api:
	ENABLE_INSTRUCTOR_MOCK=1 DATA_MODE=offline $(PYTHON) -m src.mock_instructor_api

dvc-setup:
	bash scripts/dvc_setup.sh

service:
	DATA_MODE=$${DATA_MODE:-offline} $(PYTHON) -m uvicorn src.service:app --host 0.0.0.0 --port 8000

MODAL ?= modal

modal-deploy:
	MODAL_DATA_MODE=offline $(MODAL) deploy deploy/modal_app.py

modal-deploy-replay:
	MODAL_DATA_MODE=replay $(MODAL) deploy deploy/modal_app.py

modal-stop:
	$(MODAL) app stop nvda-23i-0653

modal-logs:
	$(MODAL) app logs nvda-23i-0653
