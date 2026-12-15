.PHONY: test deb clean run

test:
	python3 -W error -m py_compile linkpod-app linkpod/*.py tests/*.py
	python3 -m unittest discover -s tests -v

deb:
	bash packaging/linux/build-deb.sh

run:
	python3 linkpod-app

clean:
	rm -rf build build-win dist
	find . -type d -name __pycache__ -exec rm -rf {} +
