#!/bin/sh
# Builds checked.gob plainly and with --gc-stats using COMPILER, then runs
# every case ROUNDS times, interleaved, PASSES passes each. Run it under
# `heavy`. Writes the lines file (1M lines, 41 MB) if LINES does not exist.
#
# Usage: sh spike/divergence-bench/run.sh COMPILER [ROUNDS] [PASSES]
set -eu
compiler=$1
rounds=${2:-2}
passes=${3:-10}
out=${OUT:-build/divbench}
export LINES=${LINES:-$out/lines.txt}
mkdir -p $out
[ -f "$LINES" ] || perl -e 'for $i (0..999999){ print "line ", $i, " ", "x" x ($i % 60), "\n" }' > "$LINES"
TURKEY_LIB=lib $compiler build -o $out/checked spike/divergence-bench/checked.gob
TURKEY_LIB=lib $compiler build --gc-stats -o $out/checked-gc spike/divergence-bench/checked.gob
cases="marker:a,m resume:a,k lines:a,k sarray:a,r,k,j slines:a,k,j"
r=1
while [ $r -le $rounds ]; do
	for cv in $cases; do
		c=${cv%%:*}
		for v in $(echo ${cv#*:} | tr , ' '); do
			echo "round $r: $($out/checked $c $v $passes)"
		done
	done
	r=$((r + 1))
done
for cv in $cases; do
	c=${cv%%:*}
	for v in $(echo ${cv#*:} | tr , ' '); do
		echo "gc $c $v: $($out/checked-gc $c $v 1 2>&1 | grep -E 'allocations' | tr '\n' ' ')"
	done
done
