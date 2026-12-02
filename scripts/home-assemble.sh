#!/bin/sh
# Assemble the site's home page:
#
#   scripts/home-assemble.sh TURKEY OUT
#
# writes OUT/index.html, OUT/home.css and OUT/home.js from home/. The page's
# editor holds home/main.gob, highlighted by `TURKEY highlight`, and is as
# many rows tall as the program has lines and as many columns wide as its
# longest line, with room after it for the Run button. `TURKEY check` must accept the
# program, so the page cannot show one that does not compile. The page loads
# the playground's scripts and style sheet from OUT/playground/, which
# `scripts/playground-assemble.sh` writes. Paths are relative to the
# directory the script is run from.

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

"$turkey" check "$home/main.gob"
"$turkey" highlight "$home/main.gob" > "$tmp/highlighted"
escape "$home/main.gob" > "$tmp/source"
# The formatter ends the file with a newline, which would give the editor
# an empty last row. Both the overlay and the textarea leave it out, since
# their texts must be equal.
rows=$(wc -l < "$home/main.gob" | tr -d ' ')
# A tab is 4 columns wide, as the editor's `tab-size` lays it out.
cols=$(awk '{ gsub(/\t/, "    "); if (length > n) n = length } END { print n + 8 }' "$home/main.gob")

# Each marker stands for a whole file, which may hold `&` and newlines, so
# it is spliced in by position rather than by `sub`, whose replacement text
# gives `&` a meaning. `slurp` drops the file's last newline. The step fails
# if a marker is missing.
awk -v dir="$tmp" -v rows="$rows" -v cols="$cols" '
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
    }
    {
        $0 = splice($0, "@HIGHLIGHTED@", highlighted)
        $0 = splice($0, "@SOURCE@", source)
        $0 = splice($0, "@ROWS@", rows)
        $0 = splice($0, "@COLS@", cols)
        print
    }
    END { exit !(found["@HIGHLIGHTED@"] && found["@SOURCE@"] && found["@ROWS@"] && found["@COLS@"]) }
' "$home/index.html" > "$out/index.html"
cp "$home/home.css" "$home/home.js" "$out/"
echo "home-assemble.sh: wrote $out/index.html" >&2
