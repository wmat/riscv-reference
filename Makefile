.PHONY: all serve update-udb
all:
	python3 generator/build.py
serve:
	python3 -m http.server -d site 8000
update-udb:
	git submodule update --remote third_party/riscv-unified-db
