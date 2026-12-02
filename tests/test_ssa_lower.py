"""`src/Turkey/SsaLower.gob`: Core to the low IR.

A Core form the lowering does not handle stops one binding rather than the run,
and the `ssa` dump reports the count, so a gap is a line in a dump rather than a
crash -- and `test_nothing_is_skipped` below makes that line a failure.

What is asserted is not how *much* lowers. It is that everything which does is
well formed: `Turkey.Ssa.verify` runs over every lowered function and the dump
carries a `!!` line per complaint. There is no byte-identical oracle below Core
and there should not be -- diffing this against a JIT's IR would couple it to
the artifact it deliberately does not copy -- so the verifier stands in here,
and running the compiled programs is the check below it.
"""

import functools
import re
from pathlib import Path

import pytest

from tests import bootc, lang

REPO_ROOT = Path(__file__).resolve().parents[1]
BOOT_MAIN = REPO_ROOT / "src" / "Main.gob"
PROGRAMS = REPO_ROOT / "tests" / "programs"

# Small, and between them they reach an ordinary function, a loop, a
# user-defined type, and -- `generalization.gob` -- a lambda that survives
# `opt` plus a top-level function used as a value, which are the two cases
# closure conversion exists for. A sample rather than the corpus because these
# assertions are about *shape*; `test_boot` is what runs the whole corpus.
SAMPLE = ["adt.gob", "loops.gob", "stack.gob", "generalization.gob",
          "constructor_values.gob", "closure_abi.gob", "closure_roots.gob", "local_values.gob", "shared_nullaries.gob",
          "narrow_fields.gob"]


@functools.lru_cache(maxsize=None)
def _all() -> dict[str, str]:
    """The `ssa` dump of every sample program, in **one** invocation.

    One process for every program, and a compiled `turkey` rather than an
    interpreted one -- both from `tests.bootc`, which explains why. The dump
    has no separator between programs, by design: every one ends with its own
    count line, so splitting on that line recovers them.
    """
    paths = [PROGRAMS / name for name in SAMPLE]

    def split(text: str, wanted: list[Path]) -> list[str]:
        chunks = bootc.split_on(text, "-- lowered")
        assert len(chunks) == len(wanted), (
            f"{len(chunks)} dumps for {len(wanted)} programs:\n{text[-2000:]}")
        return chunks

    # On disk per program, so the workers of `pytest -n auto` share one run.
    texts = bootc.boot_each("ssa", paths, split)
    return {path.name: texts[path] for path in paths}


def _ssa(name: str) -> str:
    return _all()[name]


@pytest.mark.parametrize("name", SAMPLE)
def test_everything_that_lowers_is_well_formed(name):
    """The verifier after every pass, doing the job it exists for.

    A dominance violation, a jump whose arity or representation disagrees with
    its target, a branch on something that is not an `i1` -- each would be a
    `!!` line naming the function that produced it.
    """
    out = _ssa(name)
    complaints = [line for line in out.splitlines() if "!!" in line]
    assert not complaints, complaints


@pytest.mark.parametrize("name", SAMPLE)
def test_something_lowers(name):
    out = _ssa(name)
    lowered = [line for line in out.splitlines() if line.startswith("-- lowered")]
    assert len(lowered) == 1
    count = int(lowered[0].split()[2])
    assert count > 0, out


def test_the_dump_is_the_low_ir():
    """Blocks, block parameters, representations and the instruction set."""
    out = _ssa("adt.gob")
    assert "fun @" in out
    assert "; entry:" in out
    assert "ret %" in out
    # A traced pointer prints with a star, which is the collector's obligation
    # and the distinction `ptr`/`boxed` could not make while also answering a
    # register class.
    assert ":ptr*" in out


def test_a_direct_call_names_its_callee():
    """`Direct` and `Indirect` are different constructors, not a flag.

    A call to a known top-level binding is a symbol; a call to a value is
    through a closure. Instruction selection matches on which.
    """
    out = _ssa("adt.gob")
    assert "call @" in out


def test_a_pattern_match_becomes_a_tag_test_and_a_branch():
    """`CMatch` lowered: the tag, the comparison, the branch, the failure arm.

    A single-variant type has nothing to distinguish and gets no tag test --
    that case is `test_a_single_variant_pattern_reads_no_tag` -- so this asks
    for the multi-variant one, which `adt.gob` has.
    """
    out = _ssa("adt.gob")
    assert "object.tag " in out
    # Exhaustiveness has already decided this arm is unreachable. It is
    # emitted anyway so that a bug in an earlier pass stops with a name. A
    # switch naming every constructor has no such arm, and an opening is
    # tested arm by arm, so an existential match is where one survives. It
    # has to be a match on a value whose constructor Opt cannot see, as
    # `paired`'s parameter is in `existential_flat.gob`: a match on a known
    # build is reduced to its arm.
    opened = lang.dump("ssa", (PROGRAMS / "existential_flat.gob").read_text())
    assert 'no match arm applied' in opened.stdout


def test_a_single_variant_pattern_reads_no_tag():
    """`Vec a = Vec(VecStorage a)` must not pay a tag test per access.

    Reading the tag to compare it against the only value it can hold is a
    load, a compare and a branch on the hot path, and the arm it branches to
    is unreachable. `Data.Vec`'s accessors are inlined wherever they are
    used and then dropped, so the program's own functions are checked whole:
    a `Vec` is the only sum they read, and Option's two constructors are told
    apart without a tag. The runtime's functions are left out, since the
    scheduler's waits match on sums of their own with several variants.
    """
    out = _ssa("stack.gob")
    functions = out.split("\nfun @")[1:]
    own = [f for f in functions if not f.startswith("Turkey.")]
    assert any(f.startswith("Main#") for f in own), out
    for f in own:
        assert "object.tag" not in f, f


def test_the_environment_is_scoped():
    """Two bindings of one name must not become one value.

    Core names are not unique -- monomorphization and inlining copy bodies --
    so an environment that only ever grows makes the second `i` in a function
    read the first one's value. That is a capture, and it reaches the verifier
    as a dominance violation rather than as a wrong answer.
    """
    for name in SAMPLE:
        out = _ssa(name)
        assert "used outside the blocks its definition dominates" not in out


def test_representations_are_converted_explicitly():
    """Byte/Int boundaries preserve explicit width conversions.

    Typed numeric boundaries require real conversions rather than
    mismatched representations.
    """
    out = _ssa("closure_abi.gob")
    assert "widen %" in out
    assert "narrow %" in out


def test_the_array_primitives_are_instructions():
    """Not runtime calls: the element representation decides the stride.

    That is a fact instruction selection must see rather than one buried in a
    callee, which is why the low IR puts the heap operations in the opcode and
    leaves the rest as calls.
    """
    out = _ssa("stack.gob")
    assert "array.get " in out
    assert "array.new " in out
    assert "array.length " in out


@pytest.mark.parametrize("name", SAMPLE)
def test_nothing_is_skipped(name):
    """The histogram is empty.

    Every Core form these programs contain reaches the low IR: the function
    bodies, the lambdas closure conversion lifts out of them, and the globals
    the module initializer computes. This is the coverage ratchet: a newly
    unhandled form is a failing test rather than a line in a dump nobody
    reads.
    """
    out = _ssa(name)
    reasons = [line for line in out.splitlines() if line.startswith("--   ")]
    assert not reasons, reasons
    counted = [line for line in out.splitlines() if line.startswith("-- lowered")]
    assert len(counted) == 1
    assert counted[0].endswith("0 skipped"), counted


@pytest.mark.parametrize("name", SAMPLE)
def test_the_globals_are_declared_and_computed(name):
    """Storage with a representation, and one function that fills it.

    A global's representation is not derivable at a use site, and both the
    initializer's store and every load need it -- so the module carries it
    rather than implying it.
    """
    out = _ssa(name)
    assert "global $" in out
    assert "fun @%module.initialize()" in out
    assert "global.store $" in out


def test_a_dictionary_is_allocated_before_its_fields():
    """The two-phase initializer, which is why it is two phases.

    A dictionary's fields are the instance's methods and a method mentions the
    dictionary it belongs to, so building the record in one step would need
    its own address before it had one. Every record-shaped dictionary is
    therefore allocated and published first and filled afterwards.
    """
    out = _ssa("adt.gob")
    body = out.split("fun @%module.initialize()")[1].split("\nfun ")[0]
    # The property per dictionary, rather than a global ordering of opcodes:
    # a method's own body allocates objects too, so counting `object.new`
    # across the whole initializer says nothing. What must hold is that the
    # store publishing a dictionary comes before the load that fills it.
    stores, loads = {}, {}
    for index, line in enumerate(body.splitlines()):
        for op, seen in (("global.store $", stores), ("global.load $", loads)):
            if op in line:
                name = line.split(op, 1)[1].split(",")[0].strip()
                seen.setdefault(name, index)
    filled = [name for name in loads if name in stores]
    assert filled, body[:400]
    for name in filled:
        assert stores[name] < loads[name], (
            f"{name} was read back before it was published")


def test_a_lambda_becomes_a_lifted_function_and_a_closure():
    # Kept in an array, which the optimizer does not see through, so that the
    # lambda is not inlined away; and capturing, so that it has an environment.
    src = """
    fun main() {
        let n = 2
        let fs = [fun(x : Int) = x * n]
        print(fs[0](21))
    }
    """
    result = lang.dump("ssa", src)
    assert result.code == 0, result.stderr
    out = result.stdout
    assert "closure.new @" in out
    assert "%lambda" in out
    # The environment remains traced; specialized scalar results stay raw.
    lifted = [line for line in out.splitlines()
              if line.startswith("fun @") and "%lambda" in line]
    assert lifted, out
    assert any("-> i64" in line for line in lifted), lifted
    assert all("%0:ptr*" in line for line in lifted), lifted


def test_a_function_value_uses_its_own_environment_first_signature():
    # Kept in an array so that the closure is used: an unused one is dead code
    # and the low IR no longer builds it.
    src = """
    fun twice(x : Int) -> Int = x * 2

    fun main() {
        let fs = [twice]
        print(fs[0](21))
    }
    """
    result = lang.dump("ssa", src)
    assert result.code == 0, result.stderr
    assert "%closure" not in result.stdout
    assert "closure.new @Main#twice" in result.stdout


def test_the_calling_conventions_are_not_confused():
    """A cross-function check, because the per-function verifier cannot see it.

    A lifted function taking three parameters and an indirect call passing two
    are both well-formed graphs; so is a direct call whose arguments disagree
    with the callee's signature, and a `ClosureNew` naming a symbol nobody
    emitted. Those are exactly what closure conversion introduces.
    """
    for name in SAMPLE:
        out = _ssa(name)
        for phrase in ("which is not a function here", "does not exist",
                       "which takes no environment", "arguments where it takes"):
            assert phrase not in out, (name, phrase)


def test_closure_signatures_keep_each_scalar_register_class():
    out = _ssa("closure_abi.gob")
    signatures = [line for line in out.splitlines()
                  if line.startswith("fun @Main#main%lambda")]
    assert signatures
    for scalar in ("i1", "i8", "i32", "i64", "f64", "unit"):
        assert any(":" + scalar in line for line in signatures), (scalar, signatures)


def test_a_narrow_field_takes_its_own_width_and_not_a_word():
    # `Flags`: its one pointer, then an `Int`, a `Float`, a `Char`, two `Bool`s
    # and a `Byte` packed into 24 bytes -- 8 header bytes and 32 of
    # fields, where a word a field would take 56.
    main = _ssa("narrow_fields.gob").split("fun @Main#main(", 1)[1].split("\nfun ", 1)[0]
    built = [line for line in main.splitlines() if "count=7 " in line and "object.new" in line]
    assert built, main
    assert all("bytes=40 pointers=1" in line for line in built), built


def test_local_storage_is_promoted_before_both_emitters():
    out = _ssa("local_values.gob")
    assert "slot.load" not in out and "slot.store" not in out, out
    local = out.split("fun @Main#local(", 1)[1].split("\nfun ", 1)[0]
    assert "cell.new" not in local, local
    assert "object.new kind=1" not in local, local
    # Captured mutable state still needs heap identity.
    assert "cell.new" in out, out


def test_nullary_objects_are_rooted_once_before_user_initializers():
    import re

    out = _ssa("shared_nullaries.gob")
    bodies = out.split("\nfun @")
    allocations = []
    for body in bodies:
        empty = re.findall(r"object\.new [^\n]*count=0\b[^\n]*", body)
        if empty:
            assert body.startswith("%module.initialize("), body
            allocations.extend(empty)
    assert allocations
    assert len(allocations) == len(set(allocations)), allocations
    assert "global.load $%nullary." in out, out
    assert "global.store $%nullary." in out, out


TUPLE_MATCH = """
type H = H(Int)

fun same(a : H, b : H) -> Bool = match (a, b) { (H(x), H(y)) -> x == y }

fun both(a : Option Int, b : Option Int) -> Int = match (a, b) {
    (Some(x), Some(y)) -> x + y
    (Some(x), _) -> x
    _ -> 0
}

fun main() {
    print(show(same(H(1), H(2))))
    print(both(Some(1), Some(2)))
    print(both(Some(5), None))
    print(both(None, Some(9)))
}
"""


def test_a_match_on_a_tuple_literal_does_not_build_the_tuple():
    assert lang.output(TUPLE_MATCH) == "False\n3\n5\n0\n"
    result = lang.dump("ssa", TUPLE_MATCH)
    assert result.code == 0, result.stderr
    for name in ("same", "both"):
        body = re.search(rf"^fun @Main#{name}\(.*?^}}$", result.stdout,
                         re.M | re.S).group(0)
        assert "object.new" not in body, body


FRESH_FIELDS = """
type Pair = Pair(Int, Int)
type Counter = Counter { var n : Int }

fun nested(n : Int) -> Int {
    let p = ((n, n + 1), n + 2)
    let unused = (n, n * 2)
    p.0.1 + p.1
}

fun add(c : Counter, k : Int) -> Unit =
    if k > 0 { c.n = c.n + 1
               add(c, k - 1) }

fun record(k : Int) -> Int {
    let c = Counter { n = k }
    add(c, k)
    c.n
}

fun main() {
    print(nested(10))
    print(record(20))
}
"""


def test_a_field_of_a_fresh_immutable_object_is_its_operand():
    # A tuple read where it is built is the values it was built with, and
    # then nothing reads the allocation and it is deleted -- the unused one
    # too. A `var` field may be assigned, so it is read back.
    assert lang.output(FRESH_FIELDS) == "23\n40\n"
    result = lang.dump("ssa", FRESH_FIELDS)
    assert result.code == 0, result.stderr
    body = re.search(r"^fun @Main#nested\(.*?^}$", result.stdout,
                     re.M | re.S).group(0)
    assert "object." not in body, body
    # `add` only updates the counter's integer, so the counter is built in
    # `record`'s frame (`tests/test_escape.py`); its field is still read back.
    record = re.search(r"^fun @Main#record\(.*?^}$", result.stdout,
                       re.M | re.S).group(0)
    assert "stack.object" in record and "object.get" in record, record


def test_a_match_that_binds_the_whole_tuple_still_builds_it():
    src = """
    fun main() {
        let n = [1][0]
        match (n, n + 1) {
            (0, _) -> print("zero")
            pair -> print(pair.1)
        }
    }
    """
    assert lang.output(src) == "2\n"


def _many_array_types(count: int) -> str:
    """A program that iterates arrays at `count` element types."""
    lines = []
    for i in range(count):
        lines.append(f"type T{i} = T{i} {{ x : Int }}")
        lines.append(f"fun sum{i}(xs : Array T{i}) -> Int {{\n"
                     f"    var t = 0\n    for v in xs {{ t = t + v.x }}\n"
                     f"    t + len(xs)\n}}")
    calls = " + ".join(f"sum{i}([T{i} {{ x = {i} }}])" for i in range(count))
    lines.append(f"fun main() {{ print({calls}) }}")
    return "\n".join(lines) + "\n"


def test_a_loop_over_many_element_types_calls_no_method_indirectly():
    # Iterating arrays at forty element types: each loop's methods come out of
    # a known dictionary and are called directly.
    count = 40
    src = _many_array_types(count)
    assert lang.output(src) == f"{sum(range(count)) + count}\n"
    result = lang.dump("ssa", src)
    assert result.code == 0, result.stderr
    for i in range(count):
        body = re.search(rf"^fun @Main#sum{i}\(.*?^}}$", result.stdout,
                         re.M | re.S).group(0)
        assert not re.search(r"call %\d", body), body


def _many_map_types(count: int) -> str:
    """A program that fills maps at `count` value types, and one that `Map.put`
    stays generic in: `spread` recurses at a growing type, so it is never
    specialized by type, and calls `Map.put` with the `Hash` dictionary it was
    handed."""
    lines = [
        "fun spread[Hash k](m : Map k Int, key : k, n : Int, junk : b) -> Int {\n"
        "    if n > 0 { return spread(m, key, n - 1, (junk, junk)) }\n"
        "    Map.put(m, key, n)\n"
        "    match Map.get(m, key) {\n        Some(v) -> v\n        None -> 1\n    }\n}"]
    for i in range(count):
        lines.append(f"type V{i} = V{i} {{ x : Int }}")
        lines.append(f"fun fill{i}(m : Map Int V{i}) -> Int {{\n"
                     f"    Map.put(m, {i}, V{i} {{ x = {i} }})\n"
                     f"    match Map.get(m, {i}) {{\n"
                     f"        Some(v) -> v.x\n        None -> 0\n    }}\n}}")
    calls = " + ".join([f"fill{i}(Map.new())" for i in range(count)]
                       + ["spread(Map.new(), 5, 3, 0)"])
    lines.append(f"fun main() {{ print({calls}) }}")
    return "\n".join(lines) + "\n"


def test_a_constrained_function_builds_no_closure_per_call():
    # `Map.put` and `Map.get` take a `Hash` dictionary. Where one stays
    # generic, a call to it supplies the dictionary and the arguments
    # together: one call, with no closure over the dictionary. And once
    # `Map.get` is inlined, its `hashInto` is a method of a dictionary the
    # caller named, read as a direct call.
    count = 40
    src = _many_map_types(count)
    assert lang.output(src) == f"{sum(range(count))}\n"
    result = lang.dump("ssa", src)
    assert result.code == 0, result.stderr
    wrapped = set(re.findall(r"^fun @(\S+)%worker\(", result.stdout, re.M))
    assert wrapped
    for i in range(count):
        body = re.search(rf"^fun @Main#fill{i}\(.*?^}}$", result.stdout,
                         re.M | re.S).group(0)
        calls = {c[1:] for c in re.findall(r"call (@\S+)", body)}
        assert not calls & wrapped, body
        assert "closure.new" not in body and not re.search(r"call %\d", body), body


DIVERGING_CALLS = """
fun fail(what : String, n : Int) -> a =
    error("bad " + what + ": " + Int.toString(n) + " (" + Int.toString(n * 2) + ")")

fun refuse(n : Int) -> a = fail("refused", n + 1)

fun clamp(n : Int) -> Int = if n > 1000 { fail("clamped", n) } else { n - 1 }

fun total(xs : Array Int, n : Int) -> Int {
    var t = 0
    for var i = 0; i < n; i = i + 1 {
        if i > 900 { refuse(i) }
        t = t + clamp(xs[i])
    }
    t
}

fun main() {
    print(total([1, 2, 3], 3))
    print(total([1, 2000], 2))
}
"""


def test_a_call_that_always_panics_ends_its_block():
    # `fail` is typed `-> a` and used at `Unit` and at `Int`, so the call's
    # type says nothing; what says it never returns is its body, and the
    # bounds check's `outOfBounds` is the same. A fall-through edge from any
    # of these calls would make every loop value live across a call.
    result = lang.dump("ssa", DIVERGING_CALLS)
    assert result.code == 0, result.stderr
    body = re.search(r"^fun @Main#total\(.*?^}$", result.stdout,
                     re.M | re.S).group(0)
    lines = [line.strip() for line in body.splitlines()]
    calls = [i for i, line in enumerate(lines)
             if re.search(r"= call @(Main#fail|Main#refuse|Turkey\.Array#outOfBounds)",
                          line)]
    assert len(calls) >= 3, body
    for i in calls:
        assert lines[i + 1] == "unreachable", body
    # And the panic still leaves through every caller.
    result = lang.panics(DIVERGING_CALLS)
    assert result.stdout == "3\n", result.stdout
    assert lang.panic_message(result) == "bad clamped: 2000 (4000)"
