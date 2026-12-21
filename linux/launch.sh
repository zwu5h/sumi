#!/bin/sh
set -eu
directory=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${SUMI_PYTHON:-python3}" "$directory/sumi.py" "$@"
