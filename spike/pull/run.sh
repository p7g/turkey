#!/bin/sh
# Builds pull.gob plainly and with --gc-stats using COMPILER, then runs every
# case and variant ROUNDS times, interleaved, PASSES passes each. Run it under
# `heavy`. LINES_FILE is the 1M-line file of TIX-846's harness.
#
# Usage: sh spike/pull/run.sh COMPILER LINES_FILE [ROUNDS] [PASSES]
set -eu
compiler=$1
export SHAPE_LINES=$2
rounds=${3:-2}
passes=${4:-10}
out=${OUT:-build/pullrun}
mkdir -p $out
TURKEY_LIB=lib $compiler build -o $out/pull spike/pull/pull.gob
TURKEY_LIB=lib $compiler build --gc-stats -o $out/pull-gc spike/pull/pull.gob
cases="array:a,p,h range:a,p,h map:a,p chars:a,p lines:a,p,h kids:a,p,h zip:a,p,h resume:a,p"
r=1
while [ $r -le $rounds ]; do
	for cv in $cases; do
		for v in $(echo ${cv#*:} | tr , ' '); do
			echo "round $r: $($out/pull ${cv%%:*} $v $passes)"
		done
	done
	r=$((r + 1))
done
for cv in $cases; do
	for v in $(echo ${cv#*:} | tr , ' '); do
		echo "gc ${cv%%:*} $v: $($out/pull-gc ${cv%%:*} $v 1 2>&1 | grep -E '^\[gc\] coll' | sed 's/, bytes.*//')"
	done
done
