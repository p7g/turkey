#!/bin/sh
# Builds memo.gob with COMPILER and times `for` over an Array, a Range and
# Lines (today, a pull loop, memoized), ROUNDS interleaved rounds of PASSES
# passes. Then shows, with --gc-stats, what memoized lines keep alive over a
# 4M-line file. Run it under `heavy`.
#
# Usage: sh spike/divergence-bench/memo-run.sh COMPILER [ROUNDS] [PASSES]
set -eu
compiler=$1
rounds=${2:-2}
passes=${3:-10}
out=${OUT:-build/divbench}
mkdir -p $out
export LINES=$out/lines.txt
[ -f "$LINES" ] || perl -e 'for $i (0..999999){ print "line ", $i, " ", "x" x ($i % 60), "\n" }' > "$LINES"
[ -f $out/lines4.txt ] || perl -e 'for $i (0..3999999){ print "line ", $i, " ", "x" x ($i % 60), "\n" }' > $out/lines4.txt
TURKEY_LIB=lib $compiler build -o $out/memo spike/divergence-bench/memo.gob
TURKEY_LIB=lib $compiler build --gc-stats -o $out/memo-gc spike/divergence-bench/memo.gob
r=1
while [ $r -le $rounds ]; do
	for cv in array:a range:a lines:a lines:p lines:m; do
		echo "round $r: $($out/memo ${cv%%:*} ${cv#*:} $passes)"
	done
	r=$((r + 1))
done
for v in a p m; do
	echo "gc lines $v: $($out/memo-gc lines $v 1 2>&1 | grep -E '^\[gc\] coll' )"
	echo "gc lines4 $v, largest held: $(LINES=$out/lines4.txt $out/memo-gc lines $v 1 2>&1 | sed -n 's/.*held \([0-9]*\).*/\1/p' | sort -n | tail -1)"
done
