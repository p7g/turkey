# Statements and control flow

Turkey is a procedural language: function bodies are blocks of statements,
with assignment, loops and early exits. It is also expression-oriented: a
block, an `if`, a `match` and a `loop` all have values. This chapter covers
blocks, assignment, and each control construct, with the type each one has.

## Blocks

**Syntax**

```ebnf
block     ::= "{" (statement (separator statement)*)? "}"
statement ::= let-decl | var-decl | fun-decl
            | assignment
            | expression
separator ::= line break | ";"
```

A block is a sequence of statements in braces, separated by line breaks or
`;` ([Line breaks](lexical.md#line-breaks-and-semicolons)). The statements run
in order, and the value of the block is the value of its last statement. If
the last statement is a `let`, `var` or `fun` declaration, or the block is
empty, its value is `()`.

<!-- run -->
```kotlin
fun main() {
    let area = {
        let width = 3
        let height = 4
        width * height
    }
    print(area)
}
```

```text
12
```

A statement **cannot complete** when no way of running it reaches its end: a
`return`, `break` or `continue`; a `loop` that cannot reach one of its own
`break`s; an `if` with an `else`, or a `match`, none of whose branches can
complete; or any statement that evaluates one of these on every way through
it. The statements after it are unreachable and never run, and the compiler
warns about them ([`unreachable-code`](README.md#warnings)). The block never
produces a value, so it has any type, as `return` does:

<!-- run -->
```kotlin
fun orZero(text : String) -> Int {
    let n = match Int.parse(text) {
        Some(n) -> n
        None -> {
            print("not a number: " + text)
            return 0
        }
    }
    n * 2
}

fun main() {
    print(orZero("21"))
    print(orZero("x"))
}
```

```text
42
not a number: x
0
```

A call to a function that never returns, such as `error`, also ends the run of
a block, and the compiler warns about what follows it too, but the call does
not change the block's type, which is still that of its last statement.

A declaration in a block is visible from the next statement to the end of the
block. A block is a scope: its declarations are not visible after it.

### Discarded values

A statement whose value is not used should have type `Unit`. Computing a
value and dropping it is usually a mistake, such as calling `String.trim` and
expecting it to change the string. The program compiles, and the check
`discarded-value` warns ([Warnings](README.md#warnings)):

<!-- run -->
```kotlin
fun main() {
    let line = "  hello  "
    String.trim(line)
    print("[" + line + "]")
}
```

```text
[  hello  ]
```

<!-- stderr -->
```text
Main.gob:3:5: warning: this expression's value has type 'String' and is discarded; use it, or write 'let _ = ...' [discarded-value]
1 warning
```

To drop a value on purpose, bind it to `_`:

<!-- run -->
```kotlin
fun main() {
    let stack = [1, 2, 3]
    let _ = Vec.pop(stack)
    print(stack)
}
```

```text
[1, 2]
```

A dropped `Option` or `Either`, or a dropped value of the monad of the
[`?` block](do-notation.md) it is a statement of, is reported by the check
`discarded-monadic-value` instead. Such a statement is most often a `?` left
out: without it, `Int.parse(b)` below does not stop the block at a `None`.

<!-- run -->
```kotlin
fun total(a : String, b : String) -> Option Int {
    let x = Int.parse(a)?
    Int.parse(b)
    Some(x)
}

fun main() {
    print(total("1", "two"))
}
```

```text
Some(1)
```

<!-- stderr -->
```text
Main.gob:3:5: warning: this expression's value has type 'Option Int', the monad of this block, and is discarded; write '?' after it to bind it, or 'let _ = ...' to drop it [discarded-monadic-value]
1 warning
```

The two checks never report one statement, so `--allow discarded-value`
leaves the dropped `Option`s and `Either`s reported.

The checks apply to every statement of a block except the last one, to the
last statement of the body of a `while`, `for` or `loop`, and to the last
statement of an `if` without an `else`. An expression that never produces a
value, such as `return` or a call to `error`, is not a discarded value.

## Assignment

**Syntax**

```ebnf
assignment ::= IDENT "=" expression
             | postfix "." IDENT "=" expression
             | postfix "[" expression "]" "=" expression
```

There are three forms of assignment:

* `x = e` gives a new value to a variable declared with `var`, or to a
  function parameter.
* `r.field = e` changes a record field declared
  [`var`](types.md#mutability-and-sharing).
* `c[k] = e` replaces an element, through the [`SetIndex`](builtins.md#index)
  class's `set` method.

The new value must have the same type as the old one. An assignment is a
statement, not an expression, and has type `Unit`. There are no compound
assignment operators such as `+=`.

<!-- run -->
```kotlin
type Tally = Tally { var count : Int }

fun main() {
    var label = "start"
    label = label + "ed"
    let tally = Tally { count = 0 }
    tally.count = tally.count + 1
    let slots = [0, 0, 0]
    slots[1] = 7
    print(label)
    print(tally.count)
    print(slots)
}
```

```text
started
1
[0, 7, 0]
```

## `if`

**Syntax**

```ebnf
if-expr ::= "if" expression block ("else" (block | if-expr))?
```

The condition must be a `Bool`. It needs no parentheses, and the branches must
be blocks. `else if` chains are written directly.

`if` is an expression. With an `else`, its value is the value of whichever
branch runs, and both branches must have the same type. Without an `else`, its
type is `Unit`.

<!-- run -->
```kotlin
fun sign(n) = if n < 0 { "negative" } else if n == 0 { "zero" } else { "positive" }

fun main() {
    print(sign(-4))
    print(sign(0))
    if sign(9) == "positive" {
        print("nine is positive")
    }
}
```

```text
negative
zero
nine is positive
```

The condition cannot be a bare record expression; see
[Record construction](expressions.md#record-construction).

> **Coming from Rust.** `if` works as in Rust, including as an expression, and
> the block's last statement is its value. There is no `;` rule to decide
> whether a block returns its last value: it always does.

## `if let` and `if var`

**Syntax**

```ebnf
if-let     ::= "if" conditions block ("else" (block | if-expr))?
conditions ::= condition ("," condition)*
condition  ::= expression
             | ("let" | "var") pattern ("|" pattern)* "=" expression
```

`if let p = e { A } else { B }` evaluates `e`, and runs `A` with the pattern's
variables bound if `p` matches, or `B` otherwise. It is exactly

```text
match e {
    p -> A
    _ -> B
}
```

and without an `else`, `B` is `()`. The variables `p` binds are visible in `A`
only. `if var` is the same, except that the bound variables can be assigned
inside `A`. Like any pattern, `p` can be
[alternatives](patterns.md#alternatives), `p | q`, and every alternative must
bind the same variables.

<!-- run -->
```kotlin
fun main() {
    let queue = [3, 8]
    if let Some(last) = Vec.pop(queue) {
        print("took " + show(last))
    } else {
        print("empty")
    }
    if var Some(n) = Int.parse("41") {
        n = n + 1
        print(n)
    }
}
```

```text
took 8
42
```

### Condition lists

A head can hold several conditions separated by commas, as long as one of
them is a `let` or `var`. Each condition is either a `let` or a test, a
`Bool` expression. They are evaluated left to right, and the first one that
fails (a pattern that does not match, or a test that is `False`) runs `B`
without evaluating the rest. `A` runs only when every condition holds. Each
`let` binds its variables for the conditions after it and for `A`, and none
of them is visible in `B`.

`if let p1 = e1, c2, let p3 = e3 { A } else { B }` is approximately

```text
match e1 {
    p1 -> if c2 {
        match e3 {
            p3 -> A
            _ -> B
        }
    } else {
        B
    }
    _ -> B
}
```

except that `B` is written once, and every failing condition goes to it.

Two tests in a row are an error, because `a && b` already says that: write
`if let Some(n) = o, n > 0 && n < 10`, not `n > 0, n < 10`. A `?` can be in
the first condition but not a later one, and in a function or `do` block that
holds a `?`, a later condition cannot hold a `return`, `break` or `continue`
either. Only the first condition can match an
[existential](types.md#existential-types) constructor.

<!-- run -->
```kotlin
fun port(setting : String) -> Option Int {
    if let Some((key, value)) = String.splitOnce(setting, "="), key == "port",
       let Some(n) = Int.parse(value) {
        Some(n)
    } else {
        None
    }
}

fun main() {
    print(port("port=8080"))
    print(port("host=example.com"))
    print(port("port=eighty"))
}
```

```text
Some(8080)
None
None
```

<!-- error: two tests in a row cannot be separated by ','; join them with '&&' -->
```kotlin
fun main() {
    let o = Some(4)
    if let Some(n) = o, n > 0, n < 10 { print(n) }
}
```

## `match`

**Syntax**

```ebnf
match-expr ::= "match" expression "{" match-arm (separator match-arm)* "}"
match-arm  ::= pattern "->" expression
```

`match` evaluates its subject, then tries each arm's [patterns](patterns.md)
in order. The first arm that matches runs, with the pattern's variables bound,
and its value is the value of the `match`. All arms must have the same type.
The arms must cover every possible value of the subject
([Exhaustiveness](patterns.md#exhaustiveness)).

Arms are separated by line breaks or `;`. An arm's body is one expression,
which may be a block.

**Coming from OCaml, F# or Rust:** OCaml and F# begin each arm with `|`, and
Rust allows a `|` before an arm's patterns. Turkey does not; write the arms on
their own lines, or `match n { 0 -> "zero"; _ -> "many" }` on one.

<!-- run -->
```kotlin
type Command = Push(Int) | Pop | Clear

fun apply(stack, command) = match command {
    Push(n) -> Vec.push(stack, n)
    Pop -> {
        let _ = Vec.pop(stack)
    }
    Clear -> Vec.clear(stack)
}

fun main() {
    let stack = []
    for command in [Push(1), Push(2), Pop, Push(3)] {
        apply(stack, command)
    }
    print(stack)
}
```

```text
[1, 3]
```

## `while`

**Syntax**

```ebnf
while-expr ::= "while" expression block
```

`while c { B }` evaluates `c`, which must be a `Bool`, and runs `B` for as
long as it is `True`. Its type is `Unit`. `break` leaves the loop, and
`continue` goes straight to the next test of `c`.

<!-- run -->
```kotlin
fun main() {
    var n = 27
    var steps = 0
    while n != 1 {
        n = if n % 2 == 0 { n / 2 } else { 3 * n + 1 }
        steps = steps + 1
    }
    print(steps)
}
```

```text
111
```

## `while let` and `while var`

**Syntax**

```ebnf
while-let ::= "while" conditions block
```

`while let p = e { B }` evaluates `e` and runs `B` while `p` matches. It is
exactly

```text
loop {
    match e {
        p -> B
        _ -> break
    }
}
```

so `e` is evaluated again before every iteration, including after a
`continue`. `while var` makes the bound variables assignable inside `B`. A
`while` head takes a [condition list](#condition-lists) as an `if` head does,
and the loop ends at the first condition that fails.

<!-- run -->
```kotlin
fun main() {
    let pending = ["c", "b", "a"]
    while let Some(task) = Vec.pop(pending) {
        print("doing " + task)
    }
    let readings = [7, 120, 3, 5]
    while let Some(r) = Vec.pop(readings), r < 100 {
        print(r)
    }
}
```

```text
doing a
doing b
doing c
5
3
```

## `for` over a collection

**Syntax**

```ebnf
for-in ::= "for" pattern "in" expression block
```

`for x in e { B }` runs `B` once for each element of `e`, with `x` bound to
the element. Any type with an instance of the [`Iterator`](builtins.md#iterator)
class can be iterated. The library provides instances for arrays, maps, sets,
a string's bytes and code points, and ranges of integers. The loop's type is
`Unit`.

The loop pattern must be [irrefutable](patterns.md#irrefutable-patterns), so it
can take elements apart but cannot filter them:

<!-- run -->
```kotlin
fun main() {
    let stock = Map.new()
    stock["apples"] = 3
    stock["pears"] = 0
    for (fruit, count) in stock {
        if count == 0 {
            continue
        }
        print(fruit + ": " + show(count))
    }
    for c in String.codePoints("héllo") {
        if c == 'l' {
            break
        }
        print(c)
    }
}
```

```text
apples: 3
h
é
```

The loop asks the collection for a *cursor*, the position of its first
element, then for the element at the cursor and the cursor after it, until
there is none. It is approximately equivalent to:

```text
{
    let $seq = e
    var $cursor = iter($seq)
    loop {
        match next($seq, $cursor) {
            Iter.Yield(x, $after) -> {
                $cursor = $after
                B
            }
            Iter.Done -> break
        }
    }
}
```

`e` is evaluated once. `x` is a new immutable binding for each element; if the
element is a mutable record, `x` refers to the same record the collection
holds. See [`Iterator`](builtins.md#iterator) for how to make a type iterable.

`Int.range(from, to)` is the integers from `from` up to but not including
`to`, and is empty when `from` is not less than `to`:

<!-- run -->
```kotlin
fun main() {
    let squares = []
    for n in Int.range(1, 5) {
        Vec.push(squares, n * n)
    }
    print(squares)
    for n in Int.range(3, 3) {
        print(n)
    }
}
```

```text
[1, 4, 9, 16]
```

**Coming from Rust:** `Int.range(a, b)` is `a..b`. There is no inclusive
form, no step and no descending range; count down with
[`for` with a counter](#for-with-a-counter).

## `for` with a counter

**Syntax**

```ebnf
for-c ::= "for" statement? ";" expression ";" statement? block
```

The C-style `for init; test; step { B }` runs `init` once, then repeats: test
`test`, which must be a `Bool`, and stop if it is `False`; run `B`; run `step`.
`continue` skips the rest of `B` but still runs `step`. Its type is `Unit`.

<!-- run -->
```kotlin
fun main() {
    for var row = 1; row <= 3; row = row + 1 {
        var line = ""
        for var col = 1; col <= row; col = col + 1 {
            line = line + "*"
        }
        print(line)
    }
}
```

```text
*
**
***
```

A variable declared in `init` is visible in the test, the step and the body,
and not after the loop. Either `init` or `step` may be left out, but both `;`
are required.

`init` runs once, so the loop has one variable for all its rounds, which
`step` assigns. A function made in the body that captures it sees the value it
has when the function runs, not the value it had in the round that made the
function. `let i = i` at the start of the body makes a variable of the round's
own:

<!-- run -->
```kotlin
fun main() {
    let shared = []
    let own = []
    for var i = 0; i < 3; i = i + 1 {
        Vec.push(shared, fun() = i)
        let i = i
        Vec.push(own, fun() = i)
    }
    for f in shared { print(f()) }
    for f in own { print(f()) }
}
```

```text
3
3
3
0
1
2
```

`for x in xs` binds a new `x` for each element, so it needs no copy.

To count up by one, `for i in Int.range(from, to)` says the same with less
([`for` over a collection](#for-over-a-collection)).

## `loop`

**Syntax**

```ebnf
loop-expr ::= "loop" block
```

`loop { B }` runs `B` forever, until a `break`, a `return`, or a panic. It is
the one loop that has a value: `break e` leaves the loop with the value `e`,
and every `break` in the same loop must carry a value of the same type. A
`loop` with no `break` never finishes, so it can stand where any type is
expected ([Diverging expressions](types.md#diverging-expressions)).

<!-- run -->
```kotlin
fun main() {
    var guess = 1
    let root = loop {
        if guess * guess >= 50 {
            break guess
        }
        guess = guess + 1
    }
    print(root)
}
```

```text
8
```

## `break` and `continue`

**Syntax**

```ebnf
break-expr    ::= "break" expression?
continue-expr ::= "continue"
```

`break` leaves the innermost enclosing loop, and `continue` starts its next
iteration. Only `loop` can be left with a value; `break e` inside a `while` or
`for` is an error. Using either outside a loop is an error. Neither produces a
value, so both can appear where any type is expected.

There are no loop labels: `break` and `continue` always refer to the innermost
loop.

## `return`

**Syntax**

```ebnf
return-expr ::= "return" expression?
```

`return e` leaves the innermost enclosing function with the value `e`. Inside
a lambda, that is the lambda, not the function around it. A bare `return` returns `()`. Like `break`, it produces no
value itself and can appear where any type is expected. A function whose body
is a block does not need `return` to produce its result, because the block's
last statement already is the result.

<!-- run -->
```kotlin
fun indexOf(xs, target) {
    var i = 0
    for x in xs {
        if x == target {
            return Some(i)
        }
        i = i + 1
    }
    None
}

fun main() {
    print(indexOf(["a", "b", "c"], "b"))
    print(indexOf(["a"], "z"))
}
```

```text
Some(1)
None
```

<!-- run -->
```kotlin
fun main() {
    let clamp = fun(n) {
        if n > 10 {
            return 10
        }
        n
    }
    print(Array.map([4, 25, 9], clamp))
}
```

```text
[4, 10, 9]
```

## Summary of types

| Construct | Type |
|---|---|
| `{ ...; e }` | the type of `e`, `Unit` if the last statement is a declaration, or any type if a statement cannot complete |
| `if c { A } else { B }` | the type of `A` and `B`, which must agree |
| `if c { A }` | `Unit` |
| `if let p = e { A } else { B }` | the type of `A` and `B` |
| `match e { ... }` | the type of the arms, which must agree |
| `while`, `while let`, `for` | `Unit` |
| `loop { ... }` | the type of its `break` values, `Unit` for a bare `break`, or any type if it has no `break` |
| `return`, `break`, `continue` | any type (they never produce a value) |
| assignment | `Unit` |
