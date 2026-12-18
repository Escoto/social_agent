PYTHON ?= $(firstword $(wildcard .venv/make-test-ubuntu/bin/python3 .venv/bin/python3) python3)

.PHONY: test
test:
	$(PYTHON) -m pytest -p no:cacheprovider
