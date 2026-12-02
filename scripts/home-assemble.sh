#!/bin/sh
# Assemble the site's home page:
#
#   scripts/home-assemble.sh TURKEY OUT
#
# writes OUT/index.html, OUT/home.css and OUT/home.js from home/. The page's
# editor holds home/main.gob, highlighted by `TURKEY highlight`, and its
# output pane holds what that program prints, built by `TURKEY build` and
# run here, so the page cannot show a program that does not compile or
# output it does not print. The page loads the playground's scripts and
# style sheet from OUT/playground/, which `scripts/playground-assemble.sh`
# writes. Paths are relative to the directory the script is run from.

set -eu

if [ $# -ne 2 ]; then
    echo "usage: scripts/home-assemble.sh TURKEY OUT" >&2
    exit 2
fi
turkey=$1
out=$2
case $turkey in
    */*) turkey=$(cd "$(dirname "$turkey")" && pwd)/$(basename "$turkey") ;;
esac
home=$(cd "$(dirname "$0")/../home" && pwd)
mkdir -p "$out"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

escape() {
    sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' "$1"
}

"$turkey" highlight "$home/main.gob" > "$tmp/highlighted"
escape "$home/main.gob" > "$tmp/source"
"$turkey" build -o "$tmp/main" "$home/main.gob"
"$tmp/main" > "$tmp/stdout"
escape "$tmp/stdout" > "$tmp/output"

# Each marker stands for a whole file, which may hold `&` and newlines, so
# it is spliced in by position rather than by `sub`, whose replacement text
# gives `&` a meaning. The step fails if a marker is missing.
awk -v dir="$tmp" '
    function slurp(path,    line, text, first) {
        text = ""; first = 1
        while ((getline line < path) > 0) {
            text = text (first ? "" : "\n") line
            first = 0
        }
        close(path)
        return text
    }
    function splice(line, marker, text,    at) {
        at = index(line, marker)
        if (at == 0) return line
        found[marker] = 1
        return substr(line, 1, at - 1) text substr(line, at + length(marker))
    }
    BEGIN {
        highlighted = slurp(dir "/highlighted")
        source = slurp(dir "/source")
        output = slurp(dir "/output")
    }
    {
        $0 = splice($0, "@HIGHLIGHTED@", highlighted "\n")
        $0 = splice($0, "@SOURCE@", source "\n")
        $0 = splice($0, "@OUTPUT@", output "\n")
        print
    }
    END { exit !(found["@HIGHLIGHTED@"] && found["@SOURCE@"] && found["@OUTPUT@"]) }
' "$home/index.html" > "$out/index.html"
cp "$home/home.css" "$home/home.js" "$out/"
echo "home-assemble.sh: wrote $out/index.html" >&2
