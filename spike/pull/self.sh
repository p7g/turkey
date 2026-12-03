#!/bin/sh
# Builds two compilers from today's src/ with COMPILER: `turkey-plain`, and
# `turkey-pull`, built from a copy of src/ whose every `for P in E` reads
# `for P in PullFor.viaPull(E)`. Loops in lib/ are left as they are. Then
# times each compiling src/Main.gob, ROUNDS times interleaved. Run it under
# `heavy`.
#
# Usage: sh spike/pull/self.sh COMPILER [ROUNDS]
set -eu
compiler=$1
rounds=${2:-3}
out=${OUT:-build/pullself}
rm -rf $out
mkdir -p $out
cp -R src $out/src
cp -R lib $out/lib
cp spike/pull/PullFor.gob $out/lib/PullFor.gob
for f in $(find $out/src -name '*.gob'); do
	perl -i -pe '
		next if /^\s*--/;
		s/\bfor\s+((?:(?!\bvar\b)[^;{])+?)\s+in\s+(.+?)\s*\{/for $1 in PullFor.viaPull($2) {/g;
	' "$f"
	if grep -q "PullFor\." "$f"; then
		if grep -q "^import " "$f"; then
			perl -0 -i -pe "s/^import /import PullFor as PullFor\nimport /m" "$f"
		else
			perl -0 -i -pe "s/^(fun|type|let|class|instance) /import PullFor as PullFor\n\n\$1 /m" "$f"
		fi
	fi
done
TURKEY_LIB=lib $compiler build -o $out/turkey-plain src/Main.gob
TURKEY_LIB=$out/lib $compiler build -o $out/turkey-pull $out/src/Main.gob
r=1
while [ $r -le $rounds ]; do
	for v in plain pull; do
		start=$(perl -MTime::HiRes=time -e 'printf "%.3f", time')
		TURKEY_LIB=lib $out/turkey-$v build -o $out/out-$v src/Main.gob
		end=$(perl -MTime::HiRes=time -e 'printf "%.3f", time')
		echo "round $r: $v $(perl -e "printf '%.2f', $end - $start") s"
	done
	r=$((r + 1))
done
cmp $out/out-plain $out/out-pull && echo "both compilers write the same bytes"
