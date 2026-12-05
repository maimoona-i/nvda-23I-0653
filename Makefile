PYTHON ?= python3

.PHONY: all data extract validate test train dvc-setup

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

dvc-setup:
	bash scripts/dvc_setup.sh