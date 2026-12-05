PYTHON ?= python3

.PHONY: all data extract validate test dvc-setup

all: data test

data: extract validate

extract:
	$(PYTHON) -m src.data_pipeline extract

validate: extract
	$(PYTHON) -m src.data_pipeline validate

test:
	$(PYTHON) -m unittest discover -s tests -v

dvc-setup:
	bash scripts/dvc_setup.sh