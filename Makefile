.PHONY: test
test:
	poetry run pytest -p no:cacheprovider
