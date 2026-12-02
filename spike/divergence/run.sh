#!/bin/sh
# Builds and runs every repro with COMPILER (default build/stages/turkey),
# printing each program's output under its name. Programs named *_enumerate
# and *_stream under i8 are expected to fail to compile.
# Usage: sh spike/divergence/run.sh [COMPILER]
set -u
compiler=${1:-build/stages/turkey}
out=${TMPDIR:-/tmp}/turkey-divergence
mkdir -p "$out"
for f in spike/divergence/*.gob; do
	n=$(basename "$f" .gob)
	echo "=== $n"
	if TURKEY_LIB=lib "$compiler" build -o "$out/$n" "$f" 2>&1 | grep -v "warning\|^1 warning"; then :; fi
	[ -x "$out/$n" ] && "$out/$n"
	rm -f "$out/$n"
done
