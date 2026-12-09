PYTHON := .venv/bin/python

.PHONY: etl download-tableau transform-data generate-school-days help

# Run every task in order. Each task can also be run on its own.
etl: download-tableau transform-data generate-school-days

download-tableau:
	$(PYTHON) download-tableau/src/main.py

transform-data:
	$(PYTHON) transform-data/src/main.py

generate-school-days:
	$(PYTHON) generate-school-days/src/main.py

help:
	@echo "make etl                   Run the full pipeline (all tasks below, in order)"
	@echo "make download-tableau      Download the 6 Tableau crosstabs"
	@echo "make transform-data        Clean the downloads"
	@echo "make generate-school-days  Build school_days.csv"
