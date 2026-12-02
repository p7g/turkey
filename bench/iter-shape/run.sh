#!/bin/sh
# Builds shape.gob plainly and with --gc-stats using COMPILER, then runs every
# case and variant ROUNDS times, interleaved. Run it under `heavy`.
#
# Usage: sh bench/iter-shape/run.sh COMPILER LINES_FILE [ROUNDS] [PASSES]
set -eu
compiler=$1
export SHAPE_LINES=$2
rounds=${3:-2}
passes=${4:-10}
out=${OUT:-build/shape}
mkdir -p $out
TURKEY_LIB=lib $compiler build -o $out/shape bench/iter-shape/shape.gob
TURKEY_LIB=lib $compiler build --gc-stats -o $out/shape-gc bench/iter-shape/shape.gob
cases="array:a,c,t,h range:a,c,t,h map:a,c,t chars:a,c,t lines:a,c,t,h kids:a,c,t,n,h big:a,c,t zip:a,c,t,h resume:a,c,t peek:a,c,t q:a,c,t fork:a,c,t"
r=1
while [ $r -le $rounds ]; do
	for cv in $cases; do
		c=${cv%%:*}
		for v in $(echo ${cv#*:} | tr , ' '); do
			echo "round $r: $($out/shape $c $v $passes)"
		done
	done
	r=$((r + 1))
done
for cv in $cases; do
	c=${cv%%:*}
	for v in $(echo ${cv#*:} | tr , ' '); do
		echo "gc $c $v: $($out/shape-gc $c $v 1 2>&1 | grep -E 'allocations|by kind' | tr '\n' ' ')"
	done
done
