# Three commands a reviewer needs. Nothing here needs an API key.
PYTHON ?= python

.PHONY: help test verify probe demo cortensor

help:
	@echo "make test    - offline unit tests"
	@echo "make verify  - unit tests + the skills probe (what scripts/verify-offline.sh runs)"
	@echo "make probe   - the skills findings only (docs/ADDENDUM-2026-12-11.md)"
	@echo "make demo    - print the commands the demo video runs"
	@echo "make cortensor - prove the Cortensor Portal (OpenAI-compatible) route offline"

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -q

verify:
	PYTHON=$(PYTHON) bash scripts/verify-offline.sh

probe:
	$(PYTHON) scripts/probe_skill_admission.py

cortensor:
	$(PYTHON) scripts/prove_cortensor_route.py

demo:
	@echo "pip install -e ."
	@echo "openminion setup --provider groq --model openai/gpt-oss-20b --no-chat"
	@echo "$(PYTHON) -m triage_minion.cli --repo openminion/openminion --limit 3"
	@echo "open runs/<timestamp>/report.md"
