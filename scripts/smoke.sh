#!/bin/sh
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)

cd "$ROOT"
exec ./lamc tests/tests/cases/rosetta/test_hello_world.lam --run
