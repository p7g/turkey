# Declarations

A declaration gives a name to a function or a value. This chapter covers
functions (top-level and local), anonymous functions, `let` and `var`
bindings, type annotations, and constraint contexts. Type declarations are
covered in [Types](types.md), and classes and instances in
[Type classes](classes.md).

## Functions

**Syntax**

```ebnf
fun-decl ::= "fun" IDENT context? "(" (pattern ("," pattern)*)? ")" ("->" type)? body
body     ::= "=" expression
           | block
context  ::= "[" constraint ("," constraint)* "]"
```

A function declaration has a name, an optional [context](#contexts), a
parameter list, an optional return type, and a body. The body is either
`= expression`, for a function that fits on a line, or a
[block](statements.md#blocks), whose value is the value of its last statement:

<!-- run -->
```kotlin
fun square(x) = x * x

fun sumOfSquares(xs) {
    var total = 0
    for x in xs {
        total = total + square(x)
    }
    total
}

fun main() {
    print(sumOfSquares([1, 2, 3]))
}
```

```text
14
```

A block body can also end with [`return`](statements.md#return), and `return`
can leave a function early from anywhere inside its body.

**Parameters are patterns.** Each parameter is a
[pattern](patterns.md), usually just a name, and may carry a type annotation:
`fun area((w, h) : (Int, Int)) = w * h`. A parameter pattern must be
[irrefutable](patterns.md#irrefutable-patterns): it must match every value of
its type.

**Parameters can be reassigned.** Every name a parameter binds can be
assigned in the body, as if it had been declared with `var`. Assigning a
parameter changes only the function's own variable, never the caller's:

<!-- run -->
```kotlin
fun gcd(a, b) {
    while b != 0 {
        let rest = a % b
        a = b
        b = rest
    }
    a
}

fun main() {
    print(gcd(84, 36))
}
```

```text
12
```

**Recursion.** Every top-level function can call every other, in any order,
including itself. A group of functions that call each other is called
*mutually recursive*, and needs no forward declarations.

<!-- run -->
```kotlin
fun isEven(n) = if n == 0 { True } else { isOdd(n - 1) }
fun isOdd(n) = if n == 0 { False } else { isEven(n - 1) }

fun main() {
    print(isEven(10))
}
```

```text
True
```

**Tail calls.** A call is in *tail position* when its result is the
function's result, with nothing left to do after it: the last expression of
the body, or of a branch of an `if` or a `match` that is. A call in tail
position takes the place of its caller's frame instead of adding one, so
recursion through tail calls runs in constant stack however deep it goes.
That holds for a call through a closure too, and between functions that call
each other.

<!-- run -->
```kotlin
fun sumTo(n, total) = if n == 0 { total } else { sumTo(n - 1, total + n) }

fun main() {
    print(sumTo(100000000, 0))
}
```

```text
5000000050000000
```

Two kinds of call in tail position are still ordinary calls, and keep the
caller's frame until they return:

* a call with more arguments than fit in registers: past seven arguments
  other than `Float`s, or eight `Float`s, to a named function, and past
  seven arguments of any type to a closure;
* a call to a named function that passes a record or a closure the caller
  built, which the callee neither keeps nor returns, when the callee can
  call the caller again only through a closure. A visitor that hands each
  child of a tree a closure to call back is the usual case, and keeps a
  frame per level of the tree, as it would without the tail call.

For readers new to this: recursion that is not in tail position, such as
`n * factorial(n - 1)`, needs a frame per call, because the multiplication
still has to happen when the call returns. Its depth is limited by the size
of the stack.

**Names.** A function's name is an `IDENT`. A top-level function belongs to
its module's namespace, which it shares with top-level `let` and `var`
bindings. A function may share a name with a [class method](classes.md): the
method is still what an operator or a `for` loop calls.

## Local functions

A `fun` declaration can also appear as a statement inside a block. It is then
visible to the statements after it, and to itself, so it can be recursive:

<!-- run -->
```kotlin
fun main() {
    fun factorial(n) = if n <= 1 { 1 } else { n * factorial(n - 1) }
    print(factorial(10))
}
```

```text
3628800
```

## Anonymous functions

**Syntax**

```ebnf
lambda ::= "fun" "(" (pattern ("," pattern)*)? ")" ("->" type)? body
```

An anonymous function (a *lambda*) is written like a declaration without a
name, and it is an expression. It has the same two body forms:

<!-- run -->
```kotlin
fun main() {
    let double = fun(x) = x * 2
    let describe = fun(name, age) {
        name + " is " + show(age)
    }
    print(double(21))
    print(describe("Ada", 36))
    print(Array.map([1, 2, 3], fun(x) = x * x))
}
```

```text
42
Ada is 36
[1, 4, 9]
```

A lambda cannot have a context. A lambda on its own is not generalized: its
parameters have one type each, fixed by how it is used. A `let` that binds a
lambda can be ([Type inference](inference.md#generalization)).

**Closures.** A lambda or local function can use the variables of the scopes
around it. It captures them by reference, not by copying: if it assigns a
captured `var`, the assignment is visible outside, and if something outside
assigns it later, the lambda sees the new value.

<!-- run -->
```kotlin
fun makeCounter() {
    var count = 0
    fun() {
        count = count + 1
        count
    }
}

fun main() {
    let next = makeCounter()
    let _ = next()
    let _ = next()
    print(next())
}
```

```text
3
```

## Placeholder functions

**Syntax**

```ebnf
atom ::= "_"
       | "\" expression
```

A short function that uses its parameter once can be written without naming
it. An `_` in an expression stands for the parameter, and the expression
around it becomes the function:

<!-- run -->
```kotlin
type Planet = Planet { name : String, moons : Int }

fun main() {
    let planets = [Planet { name = "Mars", moons = 2 },
                   Planet { name = "Venus", moons = 0 }]
    print(Array.map([1, 2, 3], _ * 2))
    print(Array.map(planets, _.name))
    print(Array.map(Array.filter(planets, _.moons > 0), _.name))
}
```

```text
[2, 4, 6]
["Mars", "Venus"]
["Mars"]
```

Each is shorthand for a lambda. `_ * 2` means `fun($x) = $x * 2`, `_.name`
means `fun($x) = $x.name`, and `_.trim()` means `fun($x) = $x.trim()`.

**How far the function reaches.** The function is the smallest *boundary*
around the `_`. These are boundaries:

* a function argument, an index, a tuple component, an array element, a
  record field, and a [hole](expressions.md#string-interpolation) in a string
  literal;
* a statement, the right-hand side of a `let` or `var`, a function body, a
  match arm, and the value of `return` or `break`.

Operators, field access, `.0` projection, `?`, `!`, `:` annotations and the
function being called are not boundaries, and neither are grouping
parentheses. So `_ * 2 + 1` is one function, and so is `(_ + 1) * 2`.

**A bare `_`.** When a function argument, index, tuple component, array
element or record field is *nothing but* `_`, the function is the call, index,
tuple, array or record it belongs to, and nothing around that. That is what
makes `pow(_, 2)` a function, rather than passing a function to `pow`:

<!-- run -->
```kotlin
fun pow(x, n) {
    var result = 1
    for var i = 0; i < n; i = i + 1 { result = result * x }
    result
}

fun main() {
    print(Array.map([1, 2, 3], pow(_, 2)))
    print(Array.map(["a", "b"], (_, 0)))
    print([1, 2, 3] |> Array.map(_, pow(_, 2)) |> Array.filter(_, _ > 1))
}
```

```text
[1, 4, 9]
[("a", 0), ("b", 0)]
[4, 9]
```

In the second line the tuple's first component is a bare `_`, so the function
is the whole tuple: `fun($x) = ($x, 0)`. In the third, each stage is its own
function, because each `_` stops at its call: the pipeline is roughly
`pipe(pipe([1, 2, 3], fun($a) = Array.map($a, fun($x) = pow($x, 2))),
fun($b) = Array.filter($b, fun($y) = $y > 1))`.

So a call with a bare `_` is a function even where an operator or a field
access follows it. `label(_) + "!"` adds a function to a string, which is an
error; write `\label(_) + "!"`, explained below.

<!-- error: where '_' means 'fun($x) = label($x)' -->
```kotlin
fun label(name) = "<" + name + ">"

fun main() {
    print(Array.map(["Mars", "Venus"], label(_) + "!"))
}
```

Because a function argument is a boundary, a `_` inside a call inside an
argument makes a function for the inner call, not for the outer one.
`show(_ * 2)` means `show(fun($x) = $x * 2)`, so this is an error:

<!-- error: where '_' means 'fun($x) = $x * 2' -->
```kotlin
fun main() {
    print(Array.map([1, 2, 3], show(_ * 2)))
}
```

When a type error is reported at a call or an operator whose argument is a
placeholder function, the message says what the `_` was taken to mean.

A function made by `_` has one parameter and uses it once: a second `_` in the
same function is an error. `_` on its own as a whole statement, `let` or
function body is an error too; write `fun(x) = x`.

<!-- error: '_' appears more than once in this function -->
```kotlin
fun main() {
    print(Array.map([1, 2, 3], _ * _))
}
```

A statement is a boundary, so a block can end in a placeholder function and
answer it. `return _ + doubled` would answer the same function.

<!-- run -->
```kotlin
fun scale(factor) = _ * factor

fun offset(by) {
    let doubled = by * 2
    _ + doubled
}

fun main() {
    print(scale(3)(5))
    print(offset(1)(10))
}
```

```text
15
12
```

**Conditions.** A `_` cannot be used in the condition of `if` or `while`, the
sequence of `for`, the value `match` inspects, or the target of an assignment.
The function it would make there could never be used, so the compiler says so
rather than reporting a type error.

<!-- error: '_' cannot be used in the condition of 'if' -->
```kotlin
fun main() {
    let n = 3
    if _ > n { print("big") }
}
```

**Marking the start with `\`.** `\` in front of an expression makes it a
function of every `_` inside it, however deeply they are nested. It reaches
as far right as a lambda body would. Inside it, every `_` is the same
parameter, and none of the boundaries above apply:

<!-- run -->
```kotlin
type Planet = Planet { name : String, moons : Int }

fun label(name) = "<" + name + ">"

fun main() {
    let planets = [Planet { name = "Mars", moons = 2 },
                   Planet { name = "Venus", moons = 0 }]
    print(Array.map(planets, \label(_.name)))
    print(Array.map(planets, \_.name + " has " + show(_.moons)))
    print(Array.map([1, 2, 3], \Array.map([_, _ * 10], \_ + 1)))
}
```

```text
["<Mars>", "<Venus>"]
["Mars has 2", "Venus has 0"]
[[2, 11], [3, 21], [4, 31]]
```

`\label(_.name)` means `fun($x) = label($x.name)`; without the `\`, the
argument `_.name` would be the function. A `\` inside another `\` makes its
own function of the `_`s inside it, as the last line shows. A `\` with no `_`
in it is an error.

A `_` in a parameter list is a pattern, not a placeholder. In
`fun(_) = lookup(_, table)` the parameter binds nothing, and `lookup(_, table)`
is a function of its own, so the lambda returns a function. The compiler warns
about a `fun` whose parameter is `_` and whose body makes a function with `_`
([`ambiguous-underscore`](README.md#warnings)), unless that function starts
with `\`.

The rest of the expression is evaluated each time the function is called,
exactly as it would be in the lambda it stands for.

**Coming from Scala:** this is Scala's placeholder syntax, with three
differences. Grouping parentheses are not a boundary, so `(_ + 1) * 2` is one
function, where in Scala the parentheses would end it. A bare `_` argument
makes a function of its call alone, so `f(_) + 1` adds a function to `1`,
where in Scala it would be `x => f(x) + 1`. And `_ + _` is an error rather
than a function of two parameters; use `fun(a, b) = a + b`.

**Coming from Haskell:** `\` starts a function, as it does in Haskell, but it
takes no parameter list. The parameter is `_`.

## `let` and `var`

**Syntax**

```ebnf
let-decl ::= "let" pattern "=" expression ("else" block)?
var-decl ::= "var" pattern "=" expression ("else" block)?
```

`let` binds the names in a pattern to the parts of a value. The binding cannot
be changed afterwards. `var` does the same, but each name it binds can later
be [assigned](statements.md#assignment) a new value of the same type.

<!-- error: cannot assign to 'limit': it was bound with 'let' -->
```kotlin
fun main() {
    let limit = 10
    limit = 20
}
```

Without an `else`, the pattern must be
[irrefutable](patterns.md#irrefutable-patterns), so `let (x, y) = point` is
fine and `let Some(x) = maybe` is an error. For a pattern that might not match,
add an `else` block that leaves
([`let ... else`](statements.md#let--else-and-var--else)), or use
[`if let`](statements.md#if-let-and-if-var) or [`match`](statements.md#match).

`let` and `var` decide whether the *name* can be pointed at something else.
They do not decide whether the value is mutable. A `let` binding of a
record can still have its [`var` fields](types.md#mutability-and-sharing)
assigned.

A `let` or `var` in a block is visible to the statements after it. A later
`let` with the same name *shadows* the earlier one: the earlier binding still
exists but can no longer be named.

<!-- run -->
```kotlin
fun main() {
    let input = "42"
    let input = Int.parse(input)
    print(input)
}
```

```text
Some(42)
```

### Top-level bindings

`let` and `var` can also appear at the top level of a module. A top-level
`var` is a global variable that any function in the module can assign.

<!-- run -->
```kotlin
var calls = 0

fun track(x) {
    calls = calls + 1
    x
}

let answer = track(40) + 2

print(answer)
print(calls)
```

```text
42
1
```

### Top-level statements

**Syntax**

```ebnf
top-level ::= ... | assignment | expression
```

The entry module can also have statements at the top level: a call, an
assignment, an `if`, a `match`, a loop or a block, anything that can be a
statement of a [block](statements.md#blocks). A statement at the top level
runs once, as the program starts, in the order described below. It binds
no name, and the value of an expression statement is discarded, as a
block's statement's is:

<!-- run -->
```kotlin
var total = 0

for n in [1, 2, 3] {
    total = total + n
}

if total > 5 {
    print("big: " + Int.toString(total))
}
```

```text
big: 6
```

A `var` declared at the top level is still a global variable, even beside
statements: functions read and assign it, and a later statement sees what an
earlier one stored in it.

`return`, `break` and `continue` cannot be top-level statements, since there
is no function to return from and no loop to leave, and neither can a `?`
outside a `do` block. Only the entry module can have top-level statements. In
any other module they are an error, and the code belongs in a function:

<!-- module: Greeting.gob -->
```kotlin
export (greeting)

let greeting = "hello"
print(greeting)
```

<!-- error: only the entry module can have statements at the top level; move this one into a function -->
```kotlin
import Greeting (greeting)

print(greeting)
```

### Initialization order

Before the program calls [`main`](modules.md#the-entry-point), every
top-level `let`, `var` and statement runs, each exactly once. Within a module,
they run in the order they are written, with one exception: before one runs,
every top-level binding it uses that has not been initialized yet is
initialized first. A binding is used when the initializer or statement
mentions it, and also when a function it mentions, directly or through other
functions or instance methods, mentions it, whether the function is called
or passed as a value; and the bindings a used binding
uses are needed too. The needed bindings run one at a time: each time, the
earliest-written one whose own needs have all run goes next. So they run in
written order, except that a later-written binding runs before an
earlier-written one when that one needs it.

So statements never change places among themselves. A binding moves earlier
only when something earlier needs it, and it moves just far enough. Here
`banner` is written after the statement that prints it, and so it is
initialized right before that statement, while `print("last")` stays last:

<!-- run -->
```kotlin
print("first")
print(banner)
print("last")

let banner = shout("middle")

fun shout(text) {
    print("making the banner")
    text + "!"
}
```

```text
first
making the banner
middle!
last
```

Here the statement needs `a` and `b`, and `a` needs `c`. `b` and `c` are
ready together, and `b` is written first, so it runs first; `c`, written
last, runs before `a` only because `a` needs it:

<!-- run -->
```kotlin
print(a + b)

let a = say("a", c)
let b = say("b", 2)
let c = say("c", 3)

fun say(name : String, n : Int) -> Int {
    print(name)
    n
}
```

```text
b
c
a
5
```

Only functions can depend on each other in a cycle; a cycle that includes a
`let` or `var` is an error:

<!-- error: only functions can be mutually recursive -->
```kotlin
let a = b + 1
let b = a + 1
```

Across modules, the same rule applies to the whole program, with modules in
this order:

* Outside an import cycle, a module's items run after those of the modules
  it imports.
* A module's imports are visited in the order they are written, and each
  imported module runs at its first import, so two modules that do not
  refer to each other run in the order their first imports are written.
* In an [import cycle](modules.md#modules-and-files), the modules form one
  order, and the one the program reaches first runs first. A binding of
  any module of the cycle moves earlier when an earlier item needs it, as
  within one module.

<!-- module: Tea.gob -->
```kotlin
export (tea)

let tea = "tea"
let _ = print("Tea is ready")
```

<!-- module: Coffee.gob -->
```kotlin
export (coffee)

let coffee = "coffee"
let _ = print("Coffee is ready")
```

<!-- run -->
```kotlin
import Coffee (coffee)
import Tea (tea)

print(tea + " and " + coffee)
```

```text
Coffee is ready
Tea is ready
tea and coffee
```

Compiler-designated giblet modules initialize their untraced globals before
any managed allocation, including string-literal interning. Their initializers
may not allocate, depend on globals outside giblet modules, or use `Prim.error`
directly or through a helper. They can report failures through
`Turkey.Process.panic` with `Prim.cString`. Mutable giblet globals use direct
storage rather than heap cells. These rules apply only to designated library
modules.

Once every top-level binding and statement has run, the program calls
[`main`](modules.md#the-entry-point), if the entry module has one.

## Type annotations

A parameter, a return type, a pattern and an expression can each be given a
type:

<!-- check -->
```kotlin
fun scale(factor : Float, xs : Array Float) -> Vec Float {
    let result : Vec Float = []
    for x in xs {
        Vec.push(result, x * factor)
    }
    result
}
```

Annotations are optional. A function with no annotations has its type
inferred ([Type inference](inference.md)). What an annotation means depends on
how much of the function's header is annotated.

### Signatures

A function whose parameters are **all** annotated and which has a return type
has a **signature**. Its type is exactly what the header says: the body is
checked against it, and the body may not make the type less general. Each type
variable in a signature stands for *any* type that a caller chooses, and the
[context](#contexts) must list every constraint the body needs.

<!-- error: no instance for 'Show a' -->
```kotlin
fun describe(x : a) -> String = show(x)
```

With the constraint written, the same function is accepted:

<!-- run -->
```kotlin
fun describe[Show a](x : a) -> String = "<" + show(x) + ">"

fun main() {
    print(describe(3))
    print(describe([True]))
}
```

```text
<3>
<[True]>
```

A signature is also what lets a function call itself at a different type. This
is called *polymorphic recursion*. It cannot be inferred, so it needs a
signature:

<!-- run -->
```kotlin
type Nested a = Flat(a) | Deeper(Nested (Array a))

fun depth(n : Nested a) -> Int = match n {
    Flat(_) -> 0
    Deeper(inner) -> 1 + depth(inner)
}

fun main() {
    print(depth(Deeper(Deeper(Flat([[1]])))))
}
```

```text
2
```

Without the annotation on `n`, the recursive call would force `a` and
`Array a` to be the same type, which is an error.

A type variable that a signature quantifies belongs to its function. That is
a name the signature writes for the first time, not one it takes from a
function around it ([Scope of type variables](#scope-of-type-variables)). The
body cannot make it equal to a type from outside the function, because each
caller picks its own `a` and a value outside has only one type. This holds
however the two meet, including through a field or an associated type whose
value is decided only later in the program:

<!-- error: the type variable 'a' from a signature cannot be equal to a type from outside its function -->
```kotlin
type Labeled t = Labeled { label : String, value : t }

let entries = Vec.new(4)

fun firstValue() -> a = entries[0].value

fun main() {
    Vec.push(entries, Labeled { label = "one", value = 1 })
    print(firstValue() + 1)
}
```

> **For readers new to this.** In a type like `fun(Array a) -> a`, `a` is
> *universally quantified*: the function works for every choice of `a`. A
> signature is a promise of that, and the compiler holds the body to it.

### Partial annotations

When only some of the header is annotated, the rest is inferred. What *was*
written still holds: each type variable new to the header must remain an
independent type that the body does not pin down, and the context must cover
every constraint the body places on those variables. A name the header takes
from a function around it is that function's type variable instead. Each of
these is an error:

<!-- error: the annotation on 'count' says 'a' is any type, but its body makes it 'String' -->
```kotlin
fun count(label : a, n) -> Int = if n > 3 { n } else { count("more", n + 1) }
```

<!-- error: says 'a' and 'b' are separate types, but its body makes them the same -->
```kotlin
fun pick(x : a, y : b) = if True { x } else { y }
```

<!-- error: the body of 'describe' needs 'Show a', which its annotation's context does not list -->
```kotlin
fun describe(x : a, label) = label + show(x)
```

The context covers a constraint it implies, not only one it spells: through a
class's superclasses, including its equality superclasses, and through the
equalities it writes. Here the body needs `Show (Key c)`, which the context
does not spell, but `Show (Elem c)` and `Elem c ~ Key c` together imply it.
The function's type has the context as written, and the constraints the body
places on the unannotated `n`, `Show` and a numeric type, are inferred and
added to it:

<!-- run -->
```kotlin
class Container c {
    type Elem c
    type Key c
    fun firstKey(c) -> Key c
}

type Tags = Tags(Array String)

instance Container Tags {
    type Elem = String
    type Key = String
    fun firstKey(Tags(ts)) = ts[0]
}

fun describe[Container c, Show (Elem c), Elem c ~ Key c](x : c, n) -> String =
    show(firstKey(x)) + " x" + show(n + 1)

fun main() {
    print(describe(Tags(["a", "b"]), 2))
}
```

```text
a x3
```

Annotations on types that contain no type variables, such as `n : Int`, simply
fix that type.

### Scope of type variables

A type variable is scoped to the whole function declaration: an `a` in a
parameter, the return type, and an annotation inside the body all refer to the
same type. That includes the annotations of a [local
function](#local-functions) or a lambda in the body. A name the function around
it has already written, in its header or in an annotation before it, is that
function's type variable. A local signature quantifies only the type variables
new to it.

Here `pair` is polymorphic in `c` and is used at two types, but its `k` is
`describe`'s `k`, the type of the `x` it captures:

<!-- run -->
```kotlin
fun describe(x : k) -> String {
    fun pair(y : c) -> (k, c) = (x, y)
    let (_, n) = pair(3)
    let (_, s) = pair("three")
    show(n) + " " + s
}

fun main() {
    print(describe(1.5))
    print(describe(True))
}
```

```text
3 three
3 three
```

So a local signature that reuses a name does not get a type variable of its
own. Here `twice` takes `label`'s `a`, which a caller of `label` chooses, so it
cannot be applied to a `String`:

<!-- error: expected 'a', found 'String' in a function call -->
```kotlin
fun label(x : a) -> String {
    fun twice(y : a) -> Array a = [y, y]
    show(len(twice("s")))
}
```

To give a local function a type variable of its own, use a name that the
functions around it have not written.

> **For readers new to this.** `pair`'s type is `fun(c) -> (k, c)` for every
> `c`, but for one `k`: the type that the call of `describe` it was made in
> chose. GHC calls such a variable a *scoped type variable*.

A name is one type wherever its function writes it, so two annotations cannot
make it two different types:

<!-- error: a numeric literal cannot have type 'String' -->
```kotlin
fun pick(n : Int) -> String {
    let count : j = 3
    let label : j = "three"
    label
}
```

The exception is a name new to the pattern of a `match` arm. It stands for
whatever type is in its place, and only in that arm. After the arm, the name
is free again. A name new to a pattern inside a parameter is the same, for the
function's body, unless the header also writes it in an annotation on a whole
parameter, the return type or the context. Then it is the header's type
variable, wherever it is written first. This is how to name the type an
[existential](types.md#existential-types) constructor hides, whether the arm
opened it or an enclosing one did:

<!-- run -->
```kotlin
type Shown = Shown[Show a](a)

fun describe(s : Shown) -> String {
    let shown = match s {
        Shown(v : a) -> {
            let copy : a = v
            show(copy)
        }
    }
    fun same(y : a) -> a = y
    shown + " " + show(same(3))
}

fun main() {
    print(describe(Shown(True)))
}
```

```text
True 3
```

Only such a pattern can name a hidden type. The name a `let` annotation writes
is the function's, so it cannot stand for a type that only one arm can see:

<!-- error: the type 'a' hidden by 'Shown' cannot leave the 'match' arm or function that opened it -->
```kotlin
type Shown = Shown[Show a](a)

fun describe(s : Shown) -> String {
    match s {
        Shown(v) -> {
            let copy : a = v
            show(copy)
        }
    }
}
```

## Contexts

**Syntax**

```ebnf
context    ::= "[" constraint ("," constraint)* "]"
constraint ::= qualified-CONID atype          -- a class constraint
             | type "~" type                  -- an equality
```

A context lists the constraints a function's type variables must satisfy,
including, in a local function, those it takes from the functions around it
([Scope of type variables](#scope-of-type-variables)). It goes between the
function's name and its parameters:

<!-- run -->
```kotlin
fun largest[Ord a](xs : Array a) -> a {
    var best = xs[0]
    for x in xs {
        if x > best {
            best = x
        }
    }
    best
}

fun main() {
    print(largest([3, 9, 4]))
    print(largest(["pear", "apple"]))
}
```

```text
9
pear
```

`Ord a` requires an [instance](classes.md#instances) of the class `Ord` for
whatever type `a` is at each call. A class constraint applies a class to one
type, which may be a type variable, as in `Ord a`, or a type built from one,
as in `Show (Item c)`. An equality constraint, `Item c ~ Int`, is described
under [Equality constraints](classes.md#equality-constraints).

A context is needed only when a function has a signature or annotates a type
variable. Otherwise the constraints are inferred along with the rest of the
type, and the inferred type shows them in the same bracket form.

> **Coming from Rust.** `fun largest[Ord a](xs : Array a) -> a` is
> `fn largest<A: Ord>(xs: &[A]) -> A`. The type variables are not declared;
> any lowercase name in a type is one.

## Foreign functions

### Syntax

```ebnf
foreign-decl ::= "foreign" foreign-sig body?
               | "foreign" STRING INT? "{" foreign-sig (separator foreign-sig)* "}"
foreign-sig ::= STRING "fun" IDENT "(" foreign-params? ")" "->" type
foreign-params ::= foreign-param ("," foreign-param)* ("," "..." foreign-param ("," foreign-param)*)?
foreign-param ::= (IDENT ":")? type
body ::= "=" expression | block
```

The string names the C symbol. Without a body, the declaration calls a C
function and is allowed only in the few standard library modules the compiler
lists.
With a body, it defines a C-callable Turkey function and is allowed only in a
compiler-designated *giblet* module from that library. Giblet code does not
allocate or hold a traced value across a call, so a C caller needs no
collector setup. The compiler checks this on the optimized code, including
everything a giblet calls, and refuses a giblet that could do either. Giblet
code can run before the program has started, so it also uses no string
literal, and cannot call `error`; it panics with a C string instead.
Ordinary application modules cannot declare or define foreign functions.

Every parameter and the result must state its type. A definition also needs
a name for every parameter. The boundary types are `Int`, `Float`, `Byte`,
`Char`, `Bool`, `Unit`, `Prim.Ptr` and `Prim.Int32`; traced values such as
`String` cannot cross it. `Prim.Int32` is a 32-bit integer, for a signature
that takes or returns one, and only converts: `Prim.int32FromInt` keeps an
`Int`'s low 32 bits, and `Prim.int32ToInt` reads them back as an `Int` from 0
to 2^32 - 1. A declaration accepts at most eight general-register arguments
(`Int`, `Byte`, `Char`, `Bool`, `Prim.Ptr`, `Prim.Int32`) and eight `Float`
arguments, and a definition at most seven and eight. A C symbol may be defined only once, but
several declarations may name it.

A C function that takes a variable number of arguments, such as `open` or
`fcntl`, is declared with `...` before the first argument that C does not
name. Every argument after it still states its type, so each declaration is
one way of calling the function, and a different set of trailing arguments is
another declaration of the same symbol. These are as the standard library
would write them; in an application module they are refused like any other
declaration:

<!-- error: a 'foreign' function without a body can appear only in -->
```kotlin
foreign "open" fun openCreate(path : Prim.Ptr, flags : Int, ... mode : Int) -> Int
foreign "fcntl" fun fcntlGet(fd : Int, command : Int) -> Int
foreign "fcntl" fun fcntlSet(fd : Int, command : Int, ... argument : Int) -> Int
fun main() { }
```

The trailing arguments count against the same limits as the others. Only a
declaration can be variadic; a definition cannot, since its body would have
no way to read them.

A declaration outside a block calls a function of the C library: libSystem
on macOS, and glibc's `libc.so.6` or `libm.so.6` on Linux. A function of any
other shared library is declared inside a block that names the library and
its major version: the name without its `lib` prefix or file extension, and
the version as a whole number. The block holds at least one declaration
and nothing else, each written without `foreign`, one per line:

<!-- error: a 'foreign' function without a body can appear only in -->
```kotlin
foreign "ssl" 3 {
    "SSL_new" fun sslNew(ctx : Prim.Ptr) -> Prim.Ptr
    "SSL_free" fun sslFree(ssl : Prim.Ptr) -> Unit
}

foreign "crypto" 3 {
    "ERR_get_error" fun errGetError() -> Int
}

fun main() { }
```

A program loads a library only if it calls one of the library's functions, so
importing a module with such a block costs nothing until a call to one is
reached. The executable `turkey` writes names the library on Linux as
`libssl.so.3`, the name and the major. On macOS it names the library by the
install name of `libssl.3.dylib`, which must be an absolute path.
Writing that executable reads it from the first such file in the directories
of `$TURKEY_DYLIB_PATH`, separated by colons, then in Homebrew's
`/opt/homebrew/lib` and `/usr/local/lib`, then in each Homebrew package's
`opt/*/lib` under those two. Writing a macOS executable on another machine
searches `$TURKEY_DYLIB_PATH` alone, and is refused without it.

A block with no version names a WebAssembly module, whose functions a
program compiled for `wasm32-wasi` imports from its host under that module's
name. Only that target can call one: a call reached in a program compiled for
another target stops the build. A wasm program has no C library, so there the
converse holds, and the build stops at a call to a declaration outside every
block. An import takes any number of arguments, since wasm passes them on its
operand stack, and none variadic. Across the boundary a `Prim.Ptr` is a
32-bit address, `Int` a 64-bit integer, `Prim.Int32`, `Byte`, `Char` and
`Bool` 32-bit ones, and `Float` a 64-bit float:

<!-- error: a 'foreign' function without a body can appear only in -->
```kotlin
foreign "wasi_snapshot_preview1" {
    "clock_time_get" fun clockTimeGet(id : Prim.Int32, precision : Int,
                                      time : Prim.Ptr) -> Prim.Int32
    "proc_exit" fun procExit(status : Prim.Int32) -> Unit
}

fun main() { }
```

Every block and declaration of every module the program loads, called or not,
must agree on two things, and a program in which they do not is refused at
the later of the two sites, naming the earlier one:

- every block that names a library gives it the same major version, or none;
- every declaration of a C symbol takes it from the same library, the C
  library counting as one, so declaring `free` inside a `"crypto"` block is
  refused, because the C library's `free` is declared too.

<!-- error: can appear only in a giblet module -->
```kotlin
foreign "application_callback" fun callback(x : Int) -> Int = x
fun main() { }
```
