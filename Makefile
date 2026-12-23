export PATH := $(CURDIR)/.venv/bin:$(PATH)

.PHONY: test lint verify browser demo package
demo:
	./run.sh --demo
lint:
	ruff format --check sniptiles examples tests tools
	ruff check sniptiles examples tests tools
test:
	tools/test-display python -m pytest -q
browser:
	tools/test-display python -u -m tools.check_desktop
verify: lint test browser
package:
	python -m build
