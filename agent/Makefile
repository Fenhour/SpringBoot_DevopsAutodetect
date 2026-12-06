.PHONY: install sync scan serve findings test clean

install:
	python -m venv .venv
	.venv/Scripts/python.exe -m pip install -e ".[dev]"

sync:
	.venv/Scripts/python.exe -m tracepilot sync --minutes 120

scan:
	.venv/Scripts/python.exe -m tracepilot scan

diagnose:
	.venv/Scripts/python.exe -m tracepilot scan --diagnose

serve:
	.venv/Scripts/python.exe -m tracepilot serve --port 8000

findings:
	.venv/Scripts/python.exe -m tracepilot findings

test:
	.venv/Scripts/python.exe -m pytest

clean:
	rm -rf runs/* data/*.db data/*.db-* .pytest_cache
