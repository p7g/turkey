#!/bin/sh
# Measure what compiling the compiler costs, for compilers built from
# different commits, so that a slower compiler is told apart from a bigger
# compiler source. CI runs it on every pull request
# (.github/workflows/selfcompile.yml); it runs by hand the same way.
#
# An input is a whole tree, src/ and lib/, because lib/ holds the runtime and
# the Prelude every program is compiled with. A compiler accepts only a lib/
# close to its own: the runtime's interface with the compiler and the syntax
# both move. So compare compilers from nearby commits, such as a pull
# request's base and head, and chain the ratios across a longer range.
#
#   build COMMIT DIR
#       Check COMMIT out into DIR/tree (a detached worktree of this
#       repository, made if missing; remove it afterwards with
#       `git worktree remove DIR/tree`), run its scripts/build.sh --fixpoint there and copy its
#       stage3 to DIR/stage3. stage3 is measured rather than stage2 because
#       stage2 is COMMIT's source compiled by the committed bootstrap's code
#       generation, not by COMMIT's own. Also write DIR/stage3-gc, the same
#       source compiled by stage3 with --gc-stats, where stage3 has the flag.
#
#   input COMMIT DIR
#       Write COMMIT's src/ and lib/ to DIR, as an input for `time`.
#
#   time ROUNDS NAME=COMPILER@INPUT...
#       Run every COMPILER on its INPUT/src/Main.gob, from INPUT with
#       TURKEY_LIB=lib, ROUNDS times, interleaving the runs within each round.
#       Prints one tab-separated row per run:
#
#           round name status wall_s user_s sys_s peak_bytes instructions sha size
#
#       On macOS the times, the peak memory footprint and the retired
#       instructions are /usr/bin/time -l's. On Linux the times and the
#       maximum resident set size are GNU time's, and the instructions are
#       `perf stat`'s user-mode count (`-` without perf). sha is the output's
#       SHA-1, so a run that wrote different bytes from another round shows,
#       and size is its length in bytes. Each compiler is asked for an
#       executable, or an object where it cannot write one; status is `reject`
#       where it cannot compile even an empty program against INPUT's lib/.
#
#   gc NAME=COMPILER@INPUT...
#       Run every COMPILER, built with --gc-stats, once on its input as `time`
#       does, and print one tab-separated row per run:
#
#           name status minor_collections full_collections bytes_allocated
#
#   summary FILE
#       Print per-name medians and ranges of the rows `time` wrote to FILE,
#       and whether every run exited 0 and wrote the same bytes.
#
#   compare SERIAL PARALLEL GCS BEFORE AFTER TITLE
#       Print a Markdown table of the runs named BEFORE and AFTER: medians,
#       ranges and the change. SERIAL holds `time` rows of runs with
#       TURKEY_WORKERS=1, PARALLEL of runs with the default workers, and GCS
#       `gc` rows. Instructions, output size and time come from SERIAL, peak
#       memory and wall time from PARALLEL. Print to stderr one line per
#       metric whose change is a flag: at least $BENCH_INSTRUCTIONS_THRESHOLD
#       percent (default 3) in instructions, or $BENCH_THRESHOLD percent
#       (default 1) in output size or bytes allocated. Each line is `warning`
#       (a cost, or a flagged metric that was not measured) or `notice` (a
#       saving), a tab, and the text. Time, peak memory and collections are
#       shown but never flagged. Exits 0 whatever it flags.
#
# Count instructions with TURKEY_WORKERS=1. With several workers, a thread
# that waits for a lock or for the world to stop loops on sched_yield, as
# many times as scheduling makes it, and every loop retires instructions. A
# change that serializes a parallel phase shows only in wall time with
# several workers, so PARALLEL is kept for that.
#
# Even with one worker, instructions vary by up to 2% between runs of one
# compiler, because the collector sets its budget from the mutator's and the
# marker's measured times, so where collections fall moves from run to run.
# Bytes allocated with one worker and output size do not move at all. So
# instructions are flagged at 3% and those two at 1%.
#
# On a shared machine, run it under `heavy`: these numbers mean nothing while
# another heavy command runs.

set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)

# Print the flags with which COMPILER writes a whole program from INPUT: none
# where it writes an executable by default, `-f exe` where it needs asking, and
# `-f obj` where it writes no executable at all, so the run leaves out the
# system linker. Found by compiling an empty program with each in turn; fails
# if none works, which is how a compiler rejects INPUT's lib/.
output_flags() {
    printf 'fun main() {}\n' >"$3/probe.gob"
    for f in "" "-f exe" "-f obj"; do
        # shellcheck disable=SC2086
        if (cd "$2" && TURKEY_LIB=lib "$1" build $f -o "$3/probe" "$3/probe.gob") \
            >/dev/null 2>&1; then
            echo "$f"
            return
        fi
    done
    return 1
}

# Run COMPILER with FLAGS on INPUT/src/Main.gob into OUT/exe, measured, and
# print `status wall user sys peak instructions` tab-separated. Writes the
# compiler's own output to OUT/log.
measure() {
    compiler=$1 input=$2 out=$3 flags=$4
    rm -f "$out/exe" "$out/time" "$out/perf"
    status=0
    case $(uname) in
    Darwin)
        # shellcheck disable=SC2086
        (cd "$input" && /usr/bin/time -l env TURKEY_LIB=lib \
            "$compiler" build $flags -o "$out/exe" src/Main.gob) \
            >"$out/log" 2>"$out/time" || status=$?
        awk -v s=$status '
            / real / { wall = $1; user = $3; sys = $5 }
            /peak memory footprint/ { peak = $1 }
            /instructions retired/ { ins = $1 }
            END { printf "%s\t%s\t%s\t%s\t%s\t%s\n", s, wall, user, sys,
                  peak, (ins == "" ? "-" : ins) }' "$out/time"
        ;;
    *)
        # perf counts the instructions of every thread the compiler starts;
        # `:u` leaves out the kernel's, which vary with the machine's load.
        # GNU time writes to its own file, so the compiler's stderr stays
        # apart from the measurements.
        perf=
        if command -v perf >/dev/null 2>&1 &&
            perf stat -x, -e instructions:u true >/dev/null 2>&1; then
            perf="perf stat -x, -o $out/perf -e instructions:u --"
        fi
        # shellcheck disable=SC2086
        (cd "$input" && $perf /usr/bin/time -f '%e %U %S %M' -o "$out/time" \
            env TURKEY_LIB=lib "$compiler" build $flags -o "$out/exe" src/Main.gob) \
            >"$out/log" 2>&1 || status=$?
        ins=-
        [ -f "$out/perf" ] && ins=$(awk -F, '/instructions/ { print $1 }' "$out/perf")
        # GNU time prints `Command exited with non-zero status N` first on a
        # failure, so read its last line.
        tail -1 "$out/time" | awk -v s=$status -v i="$ins" '
            { printf "%s\t%s\t%s\t%s\t%s\t%s\n", s, $1, $2, $3, $4 * 1024, i }'
        ;;
    esac
}

# Split RUN, NAME=COMPILER@INPUT, into $name, $compiler and $input.
split_run() {
    name=${1%%=*}
    rest=${1#*=}
    compiler=${rest%@*}
    input=$(cd "${rest##*@}" && pwd)
}

cmd=${1:-}
[ $# -gt 0 ] && shift

case $cmd in
build)
    commit=$1
    dir=$2
    mkdir -p "$dir"
    dir=$(cd "$dir" && pwd)
    if [ -d "$dir/tree" ]; then
        git -C "$dir/tree" checkout -q --detach "$commit"
    else
        git -C "$ROOT" worktree add -q --detach "$dir/tree" "$commit"
    fi
    # A fixpoint build occasionally fails for reasons outside the commit
    # (another session's load, a flaky link), so retry it a few times. Each
    # failure is printed: one that is a fixpoint mismatch, gone on a retry,
    # is a determinism bug and must not pass unseen.
    tries=0
    until (cd "$dir/tree" && sh scripts/build.sh --fixpoint --out "$dir/stages") \
        >"$dir/build.log" 2>&1; do
        tries=$((tries + 1))
        echo "$commit: build.sh --fixpoint failed (attempt $tries of 3):" >&2
        tail -20 "$dir/build.log" >&2
        [ $tries -ge 3 ] && exit 1
    done
    cp "$dir/stages/stage3" "$dir/stage3"
    git -C "$dir/tree" rev-parse HEAD >"$dir/commit"
    rm -f "$dir/stage3-gc"
    (cd "$dir/tree" && TURKEY_LIB=lib "$dir/stage3" build --gc-stats \
        -o "$dir/stage3-gc" src/Main.gob) >>"$dir/build.log" 2>&1 ||
        echo "$commit: no --gc-stats build; see $dir/build.log" >&2
    ;;
input)
    commit=$1
    dir=$2
    mkdir -p "$dir"
    git -C "$ROOT" archive "$commit" src lib | tar -x -C "$dir"
    ;;
time)
    rounds=$1
    shift
    out=$(mktemp -d)
    r=1
    while [ $r -le "$rounds" ]; do
        for run in "$@"; do
            split_run "$run"
            if ! flags=$(output_flags "$compiler" "$input" "$out"); then
                printf '%s\t%s\treject\t-\t-\t-\t-\t-\t-\t-\n' $r "$name"
                continue
            fi
            row=$(measure "$compiler" "$input" "$out" "$flags")
            sha=- size=-
            if [ -f "$out/exe" ]; then
                sha=$(shasum "$out/exe" | cut -c1-12)
                size=$(wc -c <"$out/exe" | tr -d ' ')
            fi
            printf '%s\t%s\t%s\t%s\t%s\n' $r "$name" "$row" "$sha" "$size"
            case $row in
            0*) ;;
            *) tail -5 "$out/log" >&2 ;;
            esac
        done
        r=$((r + 1))
    done
    rm -rf "$out"
    ;;
gc)
    out=$(mktemp -d)
    for run in "$@"; do
        split_run "$run"
        if [ ! -x "$compiler" ] ||
            ! flags=$(output_flags "$compiler" "$input" "$out"); then
            printf '%s\treject\t-\t-\t-\n' "$name"
            continue
        fi
        status=0
        # shellcheck disable=SC2086
        (cd "$input" && TURKEY_LIB=lib "$compiler" build $flags \
            -o "$out/exe" src/Main.gob) >"$out/log" 2>&1 || status=$?
        # The collector prints its totals as it exits:
        #   [gc] collections N, allocations N, bytes N (N MB)
        #   [gc] minor N, full N, remembered N
        awk -v n="$name" -v s=$status '
            /^\[gc\] collections / { bytes = $7 }
            /^\[gc\] minor / { minor = $3; full = $5 }
            END { gsub(",", "", minor); gsub(",", "", full)
                  printf "%s\t%s\t%s\t%s\t%s\n", n, s,
                      (minor == "" ? "-" : minor), (full == "" ? "-" : full),
                      (bytes == "" ? "-" : bytes) }' "$out/log"
    done
    rm -rf "$out"
    ;;
summary)
    file=$1
    awk -F'\t' '
        { n = $2; k = ++count[n]; wall[n, k] = $4; user[n, k] = $5
          fp[n, k] = $7; ins[n, k] = $8
          if ($3 != 0) bad[n] = 1
          if (!(n in sha)) { sha[n] = $9; order[++names] = n }
          else if (sha[n] != $9) differ[n] = 1 }
        function med(a, n, c,   i, j, t, v) {
            for (i = 1; i <= c; i++) v[i] = a[n, i] + 0
            for (i = 2; i <= c; i++)
                for (j = i; j > 1 && v[j - 1] > v[j]; j--) {
                    t = v[j]; v[j] = v[j - 1]; v[j - 1] = t }
            lo = v[1]; hi = v[c]
            return c % 2 ? v[(c + 1) / 2] : (v[c / 2] + v[c / 2 + 1]) / 2
        }
        END {
            printf "%-14s %5s %16s %16s %18s %14s  %s\n", "name", "runs",
                "wall s (range)", "user s (range)", "peak MB (range)",
                "Ginstr (range)", "check"
            for (i = 1; i <= names; i++) {
                n = order[i]; c = count[n]
                w = med(wall, n, c); wl = lo; wh = hi
                u = med(user, n, c); ul = lo; uh = hi
                f = med(fp, n, c) / 1e6; fl = lo / 1e6; fh = hi / 1e6
                g = med(ins, n, c) / 1e9; gl = lo / 1e9; gh = hi / 1e9
                printf "%-14s %5d %5.2f (%4.2f-%4.2f) %5.2f (%5.2f-%5.2f) %5.0f (%4.0f-%4.0f) %6.1f (%5.1f-%5.1f)  %s\n",
                    n, c, w, wl, wh, u, ul, uh, f, fl, fh, g, gl, gh,
                    (bad[n] ? "FAILED" : (differ[n] ? "OUTPUT DIFFERS" : "ok"))
            }
        }' "$file"
    ;;
compare)
    serial=$1 parallel=$2 gcs=$3 before=$4 after=$5 title=$6
    awk -F'\t' -v b="$before" -v a="$after" -v title="$title" \
        -v exact="${BENCH_THRESHOLD:-1}" -v counted="${BENCH_INSTRUCTIONS_THRESHOLD:-3}" '
        # Collect each run of BEFORE and AFTER: `time` rows of one-worker
        # runs from the first file and of many-worker runs from the second,
        # and `gc` rows from the third. A metric is keyed by its file, "1."
        # or "n.", since the two kinds of run differ in every one. Files are
        # told apart by name, since an empty one has no first record.
        { file = FILENAME == ARGV[1] ? 1 : (FILENAME == ARGV[2] ? 2 : 3) }
        file <= 2 && ($2 == b || $2 == a) {
            n = $2; f = file == 1 ? "1." : "n."
            if ($3 != 0) { bad[n] = $3; next }
            k = ++runs[n, f]
            v[n, f "wall", k] = $4; v[n, f "user", k] = $5
            v[n, f "peak", k] = $7; v[n, f "ins", k] = $8; v[n, f "size", k] = $10
            if (!(n in sha)) sha[n] = $9
            else if (sha[n] != $9) differ[n] = 1
        }
        file == 3 && ($1 == b || $1 == a) && $2 == 0 {
            gc[$1, "minor"] = $3; gc[$1, "full"] = $4; gc[$1, "bytes"] = $5
        }
        # Set lo and hi to the range of metric M of name N, and return its
        # median; "-" where any run lacks it.
        function med(n, m,   c, i, j, t, s) {
            c = runs[n, substr(m, 1, 2)]
            if (c == 0) return "-"
            for (i = 1; i <= c; i++) {
                if (v[n, m, i] == "-" || v[n, m, i] == "") return "-"
                s[i] = v[n, m, i] + 0
            }
            for (i = 2; i <= c; i++)
                for (j = i; j > 1 && s[j - 1] > s[j]; j--) {
                    t = s[j]; s[j] = s[j - 1]; s[j - 1] = t }
            lo = s[1]; hi = s[c]
            return c % 2 ? s[(c + 1) / 2] : (s[c / 2] + s[c / 2 + 1]) / 2
        }
        function cell(x, scale, fmt) {
            if (x == "-") return "-"
            if (lo == hi) return sprintf(fmt, x / scale)
            return sprintf(fmt " (" fmt "–" fmt ")", x / scale, lo / scale, hi / scale)
        }
        # Print one row: metric M of both names, or of the gc totals where G
        # is set, and its change, flagged where LIMIT is set and the change is
        # at least LIMIT percent. A flagged metric that either side lacks is
        # a warning itself, since it can no longer flag anything.
        function row(label, m, scale, fmt, limit, g,   x, y, bx, ax, d, mark) {
            if (g) {
                x = ((b, m) in gc) ? gc[b, m] : "-"; y = ((a, m) in gc) ? gc[a, m] : "-"
                bx = x == "-" ? "-" : sprintf(fmt, x / scale)
                ax = y == "-" ? "-" : sprintf(fmt, y / scale)
            } else {
                x = med(b, m); bx = cell(x, scale, fmt)
                y = med(a, m); ax = cell(y, scale, fmt)
            }
            d = ""; mark = ""
            if (x != "-" && y != "-" && x + 0 > 0) {
                d = (y - x) / x * 100
                if (limit && (d >= limit || d <= -limit)) {
                    mark = d > 0 ? "⚠️ up" : "down"
                    printf "%s\t%s: %s %+.2f%% (%s → %s)\n", (d > 0 ? "warning" : "notice"),
                        title, label, d, bx, ax > "/dev/stderr"
                }
                d = sprintf("%+.2f%%", d)
            } else if (limit) {
                mark = "⚠️ missing"
                printf "warning\t%s: %s not measured (%s → %s), so it cannot flag\n",
                    title, label, bx, ax > "/dev/stderr"
            }
            printf "| %s | %s | %s | %s | %s |\n", label, bx, ax, d, mark
        }
        END {
            printf "### %s\n\n", title
            if (b in bad || a in bad || !runs[b, "1."] || !runs[a, "1."]) {
                printf "Not compared: %s %s, %s %s.\n\n", b,
                    ((b in bad) ? "exited " bad[b] : (runs[b, "1."] ? "ran" : "did not run")), a,
                    ((a in bad) ? "exited " bad[a] : (runs[a, "1."] ? "ran" : "did not run"))
                exit
            }
            printf "Medians, range in parentheses. Flagged: a change of %s%% or more ", counted
            printf "in instructions, or of %s%% or more in output size or bytes allocated.\n\n", exact
            printf "| metric | %s | %s | change | |\n|---|---:|---:|---:|---|\n", b, a
            row("instructions, one worker (G)", "1.ins", 1e9, "%.2f", counted, 0)
            row("output size (MB)", "1.size", 1e6, "%.3f", exact, 0)
            row("bytes allocated (GB)", "bytes", 1e9, "%.3f", exact, 1)
            row("minor collections", "minor", 1, "%d", 0, 1)
            row("full collections", "full", 1, "%d", 0, 1)
            row("time, one worker (s)", "1.user", 1, "%.1f", 0, 0)
            row("peak memory (MB)", "n.peak", 1e6, "%.0f", 0, 0)
            row("wall time (s)", "n.wall", 1, "%.1f", 0, 0)
            if (differ[b] || differ[a])
                printf "\nA compiler wrote different bytes in different runs: %s%s.\n",
                    (differ[b] ? b " " : ""), (differ[a] ? a : "")
            printf "\n"
        }' "$serial" "$parallel" "$gcs"
    ;;
*)
    sed -n '2,77p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
