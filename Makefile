PYTHON ?= python3

.PHONY: all data extract validate test train service mock-api dvc-setup

all: data test

data: extract validate

extract:
	$(PYTHON) -m src.data_pipeline extract

validate: extract
	$(PYTHON) -m src.data_pipeline validate

test:
	$(PYTHON) -m unittest discover -s tests -v

train:
	$(PYTHON) -m src.ml_pipeline --snapshot all

mock-api:
	ENABLE_INSTRUCTOR_MOCK=1 DATA_MODE=offline $(PYTHON) -m src.mock_instructor_api

dvc-setup:
	bash scripts/dvc_setup.sh

service:
	DATA_MODE=$${DATA_MODE:-offline} $(PYTHON) -m uvicorn src.service:app --host 0.0.0.0 --port 8000