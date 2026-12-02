#!/bin/sh
# Builds two compilers from today's src/ with COMPILER: `turkey-plain`, and
# `turkey-stream`, built from a copy of src/ whose every `for P in E` reads
# `for P in ShapeStream.streamC(E)`. Loops in lib/ are left as they are. Then
# times each compiling src/Main.gob, ROUNDS times interleaved. Run it under
# `heavy`.
#
# Usage: sh bench/iter-shape/self.sh COMPILER [ROUNDS]
set -eu
compiler=$1
rounds=${2:-3}
out=${OUT:-build/shape/self}
rm -rf $out
mkdir -p $out
cp -R src $out/src
cp -R lib $out/lib
cp bench/iter-shape/ShapeStream.gob $out/lib/ShapeStream.gob
for f in $(find $out/src -name '*.gob'); do
	perl -i -pe '
		next if /^\s*--/;
		s/\bfor\s+((?:(?!\bvar\b)[^;{])+?)\s+in\s+(.+?)\s*\{/for $1 in ShapeStream.streamC($2) {/g;
	' "$f"
	if grep -q "ShapeStream\." "$f"; then
		if grep -q "^import " "$f"; then
			perl -0 -i -pe "s/^import /import ShapeStream as ShapeStream\nimport /m" "$f"
		else
			perl -0 -i -pe "s/^(fun|type|let|class|instance) /import ShapeStream as ShapeStream\n\n\$1 /m" "$f"
		fi
	fi
done
TURKEY_LIB=lib $compiler build -o $out/turkey-plain src/Main.gob
TURKEY_LIB=$out/lib $compiler build -o $out/turkey-stream $out/src/Main.gob
r=1
while [ $r -le $rounds ]; do
	for v in plain stream; do
		start=$(perl -MTime::HiRes=time -e 'printf "%.3f", time')
		TURKEY_LIB=lib $out/turkey-$v build -o $out/out-$v src/Main.gob
		end=$(perl -MTime::HiRes=time -e 'printf "%.3f", time')
		echo "round $r: $v $(perl -e "printf '%.2f', $end - $start") s"
	done
	r=$((r + 1))
done
cmp $out/out-plain $out/out-stream && echo "both compilers write the same bytes"
