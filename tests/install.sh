#!/bin/sh
# Installs what the tests need, in the versions that Home Assistant itself uses:
# newer ones of its libraries may not work with it.
# Usage: tests/install.sh [PYTHON]
set -eu
python=${1:-python}
requirements=$(dirname "$0")/../requirements_test.txt
"$python" -m pip install -r "$requirements"
folder=$("$python" -c 'import homeassistant; print(homeassistant.__path__[0])')
"$python" -m pip install ruff -r "$requirements" -c "$folder/package_constraints.txt"
