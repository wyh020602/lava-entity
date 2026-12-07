# lava-entity - convenience make targets (Windows users: run the commands directly)

PY ?= python
CFG ?= configs/site01.toml
RES ?= results/site01

.PHONY: install test smoke run serve lint fmt clean

install:
	$(PY) -m pip install -e ".[dev]"

test:
	$(PY) -m unittest discover -s tests -v

smoke:
	$(PY) tools/smoke.py

run:
	lava-entity run -c $(CFG)

serve:
	lava-entity serve -r $(RES)

lint:
	ruff check src tests

fmt:
	ruff format src tests

clean:
	rm -rf build .pytest_cache .ruff_cache **/__pycache__
