PYTHON := .venv/bin/python

.PHONY: etl download-tableau transform-data generate-school-days zoho-layout compile-output-files help

# Run every task in order. Each task can also be run on its own.
etl: download-tableau transform-data generate-school-days zoho-layout compile-output-files

download-tableau:
	$(PYTHON) download-tableau/src/main.py

transform-data:
	$(PYTHON) transform-data/src/main.py

generate-school-days:
	$(PYTHON) generate-school-days/src/main.py

zoho-layout:
	$(PYTHON) zoho-layout/src/main.py

compile-output-files:
	$(PYTHON) compile-output-files/src/main.py

help:
	@echo "make etl                   Run the full pipeline (all tasks below, in order)"
	@echo "make download-tableau      Download the 6 Tableau crosstabs"
	@echo "make transform-data        Clean the downloads"
	@echo "make generate-school-days  Build school_days.csv"
	@echo "make zoho-layout           Build the attendance tables in Zoho format"
	@echo "make compile-output-files  Collect the public files into compile-output-files/output/"
