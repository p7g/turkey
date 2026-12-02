# Types

Every Turkey expression has a type, checked when the program is compiled.
Types are inferred, so a program needs few annotations ([Type
inference](inference.md)). This chapter covers the types themselves: the
primitive types, tuples, function types, the data types a program declares,
type aliases, which values are mutable, and existential types.

## Type expressions

**Syntax**

```ebnf
type     ::= atype atype*                      -- application
atype    ::= IDENT                             -- type variable
           | qualified-CONID                   -- type constructor
           | "fun" "(" (type ("," type)*)? ")" "->" type
           | "(" type ")"
           | "(" type ("," type)+ ")"          -- tuple
qualified-CONID ::= CONID ("." CONID)*
```

A type is a type constructor or a type variable, applied to zero or more
arguments. Application is written by juxtaposition, as in `Option Int` or
`Map String (Array Int)`, and it associates to the left. Parentheses group.

A lowercase name in a type is a **type variable**. In a declaration it stands
for any type (`fun(Array a) -> Int`), and within one declaration the same name
stands for the same type everywhere it appears.

**Kinds.** Type constructors take arguments, and that is tracked by *kinds*.
A type that has values, such as `Int` or `Array String`, has kind `*`. `Array`
alone has kind `* -> *`: it takes one type and gives a type with values. A
type variable can stand for a constructor as well as for a complete type, so
`f a` is legal when `f` has kind `* -> *`. Kinds are never written. They are
worked out from how each type is used, and applying a type to too many or too
few arguments is an error:

<!-- error: 'Array' has kind * -> *, but a type of kind * is needed here -->
```kotlin
fun count(xs : Array) -> Int = len(xs)
```

> **For readers new to this.** A kind is the "type of a type". Kinds are what
> let a class such as `Functor` abstract over `Option` and `Array` themselves,
> rather than over `Option Int` or `Array String`.

## Primitive types

These types are built into the language, and the Prelude gives them their
names:

| Type | Values |
|---|---|
| `Int` | 64-bit signed integers |
| `Float` | 64-bit IEEE 754 floating-point numbers |
| `Byte` | integers from 0 to 255 |
| `Char` | Unicode scalar values |
| `Unit` | the single value `()` |

`String`, `Bool`, `Option`, `Either` and `Array` are not primitive. They are
declared by the library, and the language refers to them by name: a string
literal is a `String`, `if` needs a `Bool`, and a `for` loop gets an `Option`
from its iterator. `String` is described [below](#string) with the primitive
types, because its constructor is hidden, so a program can use it only as it
would a primitive type. See [Built-in types and classes](builtins.md) for the
others.

There are no implicit conversions between primitive types. Converting an
`Int` to a `Float` is an explicit call, `Float.fromInt(n)`. An *integer
literal* can still be used as a `Float`, because a literal's
type is chosen from context ([Numeric literals](inference.md#numeric-literals)).

### Int

An `Int` is a two's-complement signed 64-bit integer, from `-2^63` to
`2^63 - 1`, on every platform.

* `+`, `-`, `*` and unary `-` **panic** when the result does not fit. They
  never wrap around.
* `/` rounds toward negative infinity (*floored* division), and `%` is the
  remainder that goes with it, whose sign follows the divisor. So `-7 / 2` is
  `-4` and `-7 % 2` is `1`. For every `b` that is not zero, `a / b` and
  `a % b` satisfy `a == (a / b) * b + a % b` as arithmetic on integers;
  evaluating the right-hand side in `Int` can overflow, because `(a / b) * b`
  falls outside the range when `a` is within `b` of `Int.minValue()` or
  `Int.maxValue()`. For a positive `b`, `a % b` is always in `0` to `b - 1`,
  which is what an index into `b` buckets or a position on a clock needs.
* `/` and `%` panic when the divisor is zero, and `/` panics on the one
  quotient that does not fit, `Int.minValue() / -1`.

<!-- run -->
```kotlin
fun main() {
    print(-7 / 2)
    print(-7 % 2)
    print(7 / -2)
    print(7 % -2)
    print(-7 / -2)
    print(-7 % -2)
}
```

```text
-4
1
-4
-1
3
-1
```

<!-- panic: integer overflow -->
```kotlin
fun main() {
    var n = 1
    for var i = 0; i < 64; i = i + 1 {
        n = n * 2
    }
    print(n)
}
```

The library module `Int` has arithmetic that wraps around or returns an
`Option` instead of panicking, division that rounds toward zero, and the bitwise
operations, which the [bitwise operators](expressions.md#bitwise-operators)
`&`, `|`, `^`, `<<` and `>>` also spell. The shifts panic when the shift amount
is outside 0 to 63 rather than masking it, and `>>` copies the sign bit, where
`Int.shrUnsigned` shifts in zeros.

<!-- panic: Int.shl: shift amount 64 is outside 0..63 -->
```kotlin
fun main() {
    print(1 << 64)
}
```

`Int.quot` is the quotient rounded toward zero, and `Int.rem` the remainder
that pairs with it, whose sign follows the dividend: `Int.quot(-7, 2)` is `-3`
and `Int.rem(-7, 2)` is `-1`. `Int.divMod` returns `(a / b, a % b)` and
`Int.quotRem` returns `(Int.quot(a, b), Int.rem(a, b))`. `Int.gcd` and `Int.lcm` are
never negative, `Int.pow` and `Int.powMod` raise to a power (a negative
exponent panics, and `pow` panics on overflow like `*`; `powMod` never
overflows), and `Int.isqrt` is the floor of the square root. `Int.countOnes`,
`Int.leadingZeros` and `Int.trailingZeros` count the bits of the 64-bit
representation. `Int.parseRadix` and `Int.toStringRadix` read and write a
number in a base from 2 to 36, with letters for the digits above 9; a base
outside that range panics.

<!-- run -->
```kotlin
fun main() {
    print(Int.divMod(-7, 2))
    print(Int.quotRem(-7, 2))
    print(Int.gcd(12, 18))
    print(Int.lcm(4, 6))
    print(Int.pow(2, 10))
    print(Int.powMod(3, 200, 13))
    print(Int.isqrt(99))
    print(Int.countOnes(255))
    print(Int.parseRadix("ff", 16))
    print(Int.toStringRadix(255, 2))
}
```

```text
(-4, 1)
(-3, -1)
6
12
1024
9
9
8
Some(255)
11111111
```

### Float

A `Float` is an IEEE 754 binary64 number, and arithmetic on it follows IEEE
754 with round-to-nearest-even. Division by zero does not panic: it gives an
infinity, or NaN for `0.0 / 0.0`.

Comparisons follow IEEE 754 as well. Every comparison involving NaN is false,
including `==`, so `NaN == NaN` is false and `NaN != NaN` is true, and
`-0.0 == 0.0` is true. This makes `Float` the one type whose `Eq` and `Ord`
instances do not obey the usual laws: equality is not reflexive and ordering is
not total. There is no `%` on `Float`: `Float.fmod` and `Float.remainder`
are the C and IEEE 754 remainders, which round the quotient differently.

Two consequences follow. There is no `Hash` instance for `Float`, because a
key that is not equal to itself could be stored in a map and never found
again, so a `Float` cannot be a map key. And sorting by `<` puts NaN wherever
it happens to land. `Float.totalCompare` is the IEEE 754 total order, which
places every value, NaN included, and distinguishes `-0.0` from `0.0`:

<!-- run -->
```kotlin
fun main() {
    let nan = 0.0 / 0.0
    print(nan < 1.0)
    print(nan > 1.0)
    print(debug(Float.totalCompare(nan, 1.0)))
    print(debug(Float.totalCompare(-0.0, 0.0)))
}
```

```text
False
False
GT
LT
```

<!-- error: no instance for 'Hash Float' -->
```kotlin
fun main() {
    let prices = Map.new()
    prices[19.99] = "lunch"
}
```

Converting a `Float` to an `Int` can fail, so `Float.truncate` returns an
`Option Int`: `None` for NaN, the infinities, and anything outside the range of
`Int`. `Float.floor`, `Float.ceil`, `Float.round` and `Float.trunc` round
without leaving `Float`. `Float.fromInt` is exact up to `2^53` and rounds
beyond it.

<!-- run -->
```kotlin
fun main() {
    print(Float.truncate(-3.7))
    print(Float.truncate(1.0e300))
    print(Float.floor(-3.7))
}
```

```text
Some(-3)
None
-4.0
```

<!-- run -->
```kotlin
fun main() {
    let inf = 1.0 / 0.0
    let nan = 0.0 / 0.0
    print(inf)
    print(nan == nan)
    print(nan != nan)
    print(-0.0 == 0.0)
}
```

```text
Infinity
False
True
True
```

`show` of a `Float` is the shortest decimal that reads back as exactly the same
`Float`. It is written out in full when the value's decimal exponent is from
-4 to 15, so for magnitudes from `0.0001` up to just under `10^16`, and in
exponent form otherwise: one digit, a point, the remaining digits, `e`, a sign,
and an exponent of at least two digits. Either way there is a point with a
digit after it, `.0` if nothing else, so the text of a finite `Float` is a
valid float literal and never an integer one. Zero keeps its sign, and the
values with no literal print as `Infinity`, `-Infinity` and `NaN`.

<!-- run -->
```kotlin
fun main() {
    print(100.0)
    print(0.1 + 0.2)
    print(0.0001)
    print(0.00001)
    print(1.0e16)
    print(-2.5e-300)
    print(-0.0)
}
```

```text
100.0
0.30000000000000004
0.0001
1.0e-05
1.0e+16
-2.5e-300
-0.0
```

`Float.parse` reads a string back. It accepts a float literal without `_`
separators, with an optional leading `+` or `-`, and the three special names,
and nothing else: no surrounding space, no `1_000.0`, no `inf`. The result is the
`Float` nearest the decimal value, with an exact tie going to the one whose
last bit is zero; a value too large becomes an infinity and one too small a
zero, each keeping its sign.

<!-- run -->
```kotlin
fun main() {
    print(Float.parse("-1.5e3"))
    print(Float.parse("Infinity"))
    print(Float.parse("9007199254740993.0"))
    print(Float.parse("1_000.0"))
}
```

```text
Some(-1500.0)
Some(Infinity)
Some(9007199254740992.0)
None
```

### Byte

A `Byte` is an unsigned 8-bit integer. It exists to hold raw bytes, for
example the contents of a file, and it supports comparison but no arithmetic.
To compute with a byte, convert it to an `Int` with `Byte.toInt`.
`Byte.fromInt(n)` returns an `Option Byte` that is `None` when `n` is out of
range, and `Byte.truncate(n)` keeps the low eight bits. There is no byte
literal.

An integer stored in several bytes, as in a file format, is read with
`Byte.getLE(bytes, at, width)` or `Byte.getBE` and written with
`Byte.putLE(bytes, at, width, n)` or `Byte.putBE`: least significant byte
first, or most significant first, for a `width` from 1 to 8. They work on an
`Array Byte` or a `Vec Byte`.

<!-- run -->
```kotlin
fun main() {
    let header = Array.filled(4, Byte.truncate(0))
    Byte.putLE(header, 0, 4, 0xFEEDFACF)
    print(Byte.toInt(header[0]))
    print(Byte.getBE(header, 0, 2))
    print(Byte.getLE(header, 0, 4) == 0xFEEDFACF)
}
```

```text
207
53242
True
```

### Char

A `Char` is one Unicode scalar value: a code point from `0` to `10FFFF`,
excluding the surrogates `D800` to `DFFF`. It is written as a
[character literal](lexical.md#character-literals), such as `'a'` or
`'\u{1F600}'`.

A `Char` has no arithmetic, because adding to a scalar value means nothing
once text is encoded in a variable number of bytes. `Char.toInt` gives the
number, and `Char.fromInt` returns an `Option Char` that is `None` for a
surrogate or a number out of range:

<!-- run -->
```kotlin
fun main() {
    print(Char.toInt('A'))
    print(Char.fromInt(66))
    print(Char.fromInt(55296))
}
```

```text
65
Some('B')
None
```

`Char.digitValue` reads a decimal digit, and `Char.digitValueRadix` a digit in a
base from 2 to 36, where `a` to `z` in either case are 10 to 35:

<!-- run -->
```kotlin
fun main() {
    print(Char.digitValue('7'))
    print(Char.digitValue('x'))
    print(Char.digitValueRadix('f', 16))
}
```

```text
Some(7)
None
Some(15)
```

A `Char` is not always what a reader would call a character. `é` can be one
scalar value, or two: `e` followed by a combining accent.

### String

A `String` is an immutable sequence of bytes that is always valid UTF-8. That
guarantee holds for every string a program can create: literals cannot contain
invalid UTF-8, and a string built from bytes is checked when it is built.

Strings are not indexed and have no `len`. A byte offset can land in the
middle of a character, and "length" could mean bytes, code points or visible
characters. The library offers each of those explicitly instead. `==` and `<`
compare strings byte by byte, and `+` concatenates:

<!-- run -->
```kotlin
fun main() {
    let greeting = "hello" + ", " + "world"
    print(greeting)
    print("apple" < "banana")
    print(String.byteLength("é"))
}
```

```text
hello, world
True
2
```

A string's bytes are read through `String.bytes`, an iterator over them, or
`String.toBytes`, which returns them in a new `Array Byte`. `toBytes` shares no
storage with the string, so writing to the array leaves the string as it was.
`String.view` reads the bytes in place, without copying them, as a
[`ByteView`](builtins.md#byteview), which cannot be written.
`String.fromBytes` goes the other way, and returns `None` for bytes that are
not UTF-8:

<!-- run -->
```kotlin
fun main() {
    let word = "hé"
    for b in String.bytes(word) { print(b) }
    let copy = String.toBytes(word)
    copy[0] = Byte.truncate(72)
    print(String.fromBytes(copy))
    print(word)
}
```

```text
104
195
169
Some("Hé")
hé
```

`String.toCodePoints` returns the scalar values of a string in a new
`Array Char`, such as one row of a grid, and `String.fromCodePoints` builds a
string from any iterator of `Char`. `String.padStart` and `String.padEnd`
extend a string to a width, counted in scalar values, with a fill `Char`, and
leave a string that is already wide enough as it is:

<!-- run -->
```kotlin
fun main() {
    let row = String.toCodePoints("#.#")
    row[1] = '@'
    print(String.fromCodePoints(row))
    print(String.padStart("42", 5, '0'))
    print(String.padEnd("ab", 4, '.') + "|")
}
```

```text
#@#
00042
ab..|
```

Padding does not know about a sign: `String.padStart("-42", 6, '0')` is
`000-42`.

Comparing bytes is the same as comparing scalar values, one after another, and
nothing more. `==` does not normalize, so two strings that display the same
can be unequal, and `<` is not alphabetical order in any language: every
uppercase ASCII letter sorts before every lowercase one.

<!-- run -->
```kotlin
fun main() {
    print("\u{E9}" == "\u{65}\u{301}")
    print("Zebra" < "apple")
}
```

```text
False
True
```

### Unit

`Unit` has exactly one value, written `()`. It is the type of expressions that
are evaluated only for their effect: an assignment, a loop, a call to `print`,
or an `if` with no `else`. A function whose body produces nothing useful
returns `Unit`.

The type can be written `()` too, the way its value is. `Unit` is the usual
spelling for a function's result; `()` reads better inside a larger type:

<!-- run -->
```kotlin
type Callback = fun(String) -> ()

fun twice(f : Callback, message : String) -> Unit {
    f(message)
    f(message)
}

fun main() {
    twice(fun(m) = print(m), "hello")
}
```

```text
hello
hello
```

## Tuples

A tuple type is written `(A, B)`, `(A, B, C)`, and so on, and a tuple value is
written the same way with expressions: `(1, "one")`. A tuple has at least two
elements: `(x)` is just `x` in parentheses, `(x,)` is an error, and `()` is
[`Unit`](#unit), as a type and as a value, rather than an empty tuple.

Tuples are immutable. Their elements are read with a
[pattern](patterns.md#tuple-patterns) or with
[projection](expressions.md#tuple-projection), `t.0`, `t.1`, and so on. A tuple
of any length has `Eq`, `Ord`, `Hash`, `Debug` and `Show` wherever its
elements do ([Derived instances](classes.md#derived-instances)), so it can be
a `Map` key or a `Set` element.

<!-- run -->
```kotlin
fun divide(a, b) = (a / b, a % b)

fun main() {
    let (quotient, remainder) = divide(17, 5)
    print(quotient)
    print(remainder)
    print(divide(9, 4).1)
}
```

```text
3
2
1
```

## Function types

**Syntax**

```ebnf
function-type ::= "fun" "(" (type ("," type)*)? ")" "->" type
```

`fun(A, B) -> C` is the type of a function that takes two arguments, of types
`A` and `B`, and returns a `C`. Functions are values: they can be stored in
variables, records and arrays, passed as arguments, and returned.

Functions are **uncurried**. A function takes all of its arguments at once,
and the number of arguments is part of its type. `fun(Int, Int) -> Int` and
`fun(Int) -> fun(Int) -> Int` are different types, and there is no partial
application. A function that should take its arguments one at a time returns a
function explicitly:

<!-- run -->
```kotlin
fun adder(n : Int) -> fun(Int) -> Int = fun(x) = x + n

fun applyTwice(f : fun(Int) -> Int, x : Int) -> Int = f(f(x))

fun main() {
    let addTen = adder(10)
    print(applyTwice(addTen, 1))
}
```

```text
21
```

A function with no parameters has type `fun() -> T`.

> **Coming from Haskell.** `fun(A, B) -> C` is not `A -> B -> C`, and there is
> no arrow type without `fun`. A multi-argument function is closer to one that
> takes a tuple, except that its arity is fixed and its arguments are passed
> without building a tuple.

## Data types

**Syntax**

```ebnf
type-decl    ::= "type" CONID IDENT* (":" derive ("," derive)*)? "=" constructor ("|" constructor)*
derive       ::= "!"? qualified-CONID
constructor  ::= CONID existential? payload?
payload      ::= "(" type ("," type)* ")"          -- positional
               | "{" field (separator field)* "}"   -- record
field        ::= "var"? IDENT ":" type
separator    ::= "," | line break
existential  ::= "[" (IDENT | CONID type) ("," (IDENT | CONID type))* "]"
```

A `type` declaration introduces a new type and the **constructors** that build
its values. A value of the type is exactly one of the constructors, carrying
that constructor's payload.

<!-- run -->
```kotlin
type Suit = Hearts | Diamonds | Clubs | Spades

type Card = Card(Int, Suit)

type Hand = Empty | Holding(Card, Hand)

fun isRed(suit) = match suit {
    Hearts | Diamonds -> True
    Clubs | Spades -> False
}

fun countRed(hand) = match hand {
    Empty -> 0
    Holding(Card(_, suit), rest) -> {
        let here = if isRed(suit) { 1 } else { 0 }
        here + countRed(rest)
    }
}

fun main() {
    let hand = Holding(Card(10, Hearts), Holding(Card(3, Spades), Empty))
    print(countRed(hand))
}
```

```text
1
```

The parts of a declaration:

* **Constructors with no payload**, such as `Hearts`, are values on their own.
* **Positional payloads** are listed in parentheses, like a function's
  parameters: `Card(Int, Suit)`. A constructor with a payload is used like a
  function, `Card(10, Hearts)`, and taken apart with a pattern, `Card(rank, suit)`.
  The parentheses are required, even for a single field.
* **Record payloads** name their fields: see [Records](#records).
* **Type parameters** follow the type's name. `type Pair a b = Pair(a, b)`
  declares a type constructor of two arguments. Every type variable in a
  constructor must be one of the parameters, unless it is bound by an
  [existential bracket](#existential-types). A parameter that no constructor
  uses is allowed; it is sometimes called a *phantom* parameter.
* **Recursion.** A type may refer to itself, as `Hand` does, and a group of
  types may refer to each other.
* **Derived instances.** The compiler writes `Eq` and `Hash` for a type from
  its declaration, where its fields have them. A derive list, after `:`, asks
  for `Ord` as well, `type Suit : Ord = Hearts | ...`, or refuses one with
  `!`. See [Derived instances](classes.md#derived-instances).

A single constructor may have the same name as its type, as in
`type Card = Card(Int, Suit)`. The two live in different namespaces: `Card`
in a type is the type, and `Card` in an expression or pattern is the
constructor.

A type's constructors are taken apart with [`match`](statements.md#match) and
the other [pattern](patterns.md) forms. A value of a type with one positional
constructor can also be [projected](expressions.md#tuple-projection) like a
tuple.

> **Coming from Rust.** A `type` with several constructors is an `enum`, and
> one with a single record constructor is a `struct`. Constructors are not
> namespaced under the type: `Hearts`, not `Suit::Hearts`.

## Records

A constructor whose payload is written in braces is a **record**: its fields
have names.

<!-- run -->
```kotlin
type Item = Item {
    name : String
    price : Int
    quantity : Int
}

fun total(item) = item.price * item.quantity

fun main() {
    let pens = Item { name = "pen", price = 3, quantity = 12 }
    print(total(pens))
}
```

```text
36
```

Fields are separated by commas, or by line breaks when each field is on its
own line. The same holds wherever fields are listed: in a declaration, in a
[record expression](expressions.md#record-construction), and in a
[record pattern](patterns.md#record-patterns). A trailing comma is allowed.
Field names must be distinct within one constructor. Different types may use
the same field names. A field marked `var` can be assigned after the value is
built; every other field keeps the value it was built with (see
[Mutability and sharing](#mutability-and-sharing)).

A record constructor is still a constructor with a payload. `Item("pen", 3, 12)`
builds the same value as the record expression above, with the fields in
declaration order, and `Item(n, p, q)` is a valid pattern for it.

**Field access** with `.name` is available when the type has exactly one
constructor, and that constructor is a record. A type with several
constructors is taken apart with `match`, even if all of its constructors are
records:

<!-- error: cannot read field 'radius': 'Shape' is not a record type with one constructor; take it apart with 'match' -->
```kotlin
type Shape = Circle { radius : Float } | Square { side : Float }

fun radius(s : Shape) -> Float = s.radius
```

## Type aliases

A `type` declaration whose right-hand side is an existing type, rather than a
constructor, declares an **alias**. The alias and the type it stands for are
interchangeable everywhere.

<!-- run -->
```kotlin
type Grid = Array (Array Int)
type Pair a = (a, a)

fun swap(p : Pair Int) -> Pair Int = (p.1, p.0)

fun main() {
    let g : Grid = [[1, 2], [3, 4]]
    print(g[1][0])
    print(swap((1, 2)))
}
```

```text
3
(2, 1)
```

An alias has no constructors of its own, so it cannot have a derive list:

<!-- error: 'Pair' is a type alias, and an alias cannot derive classes -->
```kotlin
type Pair a : Eq = (a, a)
```

An alias may apply a type to any of its arguments, including two:

<!-- run -->
```kotlin
import Data.Either

type Result e = Either e Int

fun half(n : Int) -> Result String =
    if n % 2 == 0 { Right(n / 2) } else { Left("odd") }

fun main() {
    print(half(10))
    print(half(7))
}
```

```text
Right(5)
Left("odd")
```

The right-hand side of `type T = C`, or `type T = C(...)`, can read either
way: as an alias for an existing type `C`, or as a data type with one
constructor named `C`. The compiler decides as follows:

1. If there is a `|`, or the constructor has a `{ ... }` payload, it is a data
   type.
2. Otherwise, if `C` is the name of the type being declared, it is a data type:
   `type Meters = Meters(Float)` is always one.
3. Otherwise, if `C` is one of `Int`, `Float`, `Char`, `Byte`, `Unit`,
   `String`, `Bool` or `Array`, or a type in scope under that bare name, it is
   an alias. Those eight names always read as types here, even in a module
   that has none of them in scope, as after `import Prelude ()`. The types in
   scope are the types declared anywhere in the same module, the types the
   Prelude provides, and the types an import brings as bare names with a list
   such as `(Box)` or `(..)`.
4. Otherwise it is a data type with one constructor named `C`.

Only what is in scope counts. A type that some module of the program declares
does not make `C` an alias unless this module has imported it as a bare name:
not a type an imported module keeps to itself, and not a type reachable only
through a qualifier. Below, `Shapes` exports a type `Box`, and the program
imports `Shapes` without bringing `Box` into scope. So `type Crate = Box(Int)`
declares a constructor `Box`, and the alias of the imported type is written
with its qualifier:

<!-- module: Shapes.gob -->
```kotlin
export (Box(..))

type Box = Box { side : Int }
```

<!-- run -->
```kotlin
import Shapes as Shapes

type Crate = Box(Int)

type Parcel = Shapes.Box

fun weight(c : Crate) -> Int {
    let Box(n) = c
    n * 10
}

fun side(p : Parcel) -> Int = p.side

fun main() {
    print(weight(Box(3)))
    print(side(Shapes.Box { side = 2 }))
}
```

```text
30
2
```

Any other right-hand side, such as `Option e` or `Either Int e`, is an alias,
since a constructor's payload is written in one pair of parentheses. If its
`C` is not a known type, it is an error that says so.

<!-- error: write 'Circle(...)' -->
```kotlin
type Shape = Circle Float
```

The right-hand side of an alias must be a type with values, so `type A = Array`
is an error. An alias must be given all of its arguments wherever it is used,
because it cannot be partially applied, and an alias cannot refer to itself.

<!-- error: an alias cannot be partially applied -->
```kotlin
type Pair a = (a, a)

fun first(p : Pair) = p.0
```

> **Coming from Haskell.** An alias is `type`, and a data type is also `type`.
> Turkey has no `newtype`: `type Meters = Meters(Float)` is an ordinary data
> type with one constructor.

## Mutability and sharing

Whether a value can be changed depends on its type, not on how it was bound.
A record field can be assigned only if its declaration marks it `var`:

<!-- check -->
```kotlin
type Account = Account { owner : String, var balance : Int }
```

* **Mutable:** arrays, whose elements can be assigned; `Vec`s, whose
  elements can be assigned and which can also grow and shrink; and records
  with at least one `var` field. An `Array` keeps the length it was made
  with ([`Array`](builtins.md#array)). Only a record's `var` fields can be
  assigned ([Assignment](statements.md#assignment)); `owner` above is fixed
  when the `Account` is built.
* **Immutable:** everything else. That is every primitive type, every string,
  every tuple, every function, every positional constructor, every record
  with no `var` field, and every type with more than one constructor, even
  when the constructors are records.

`var` is allowed only in a type with exactly one constructor, and not in an
existential one. An assignment `r.name = e` names a field of whatever `r`
holds, and in a type with several constructors that would be a field only
some of its values have:

<!-- error: field 'radius' cannot be 'var': 'Shape' has more than one constructor -->
```kotlin
type Shape = Circle { var radius : Float } | Square { side : Float }
```

Mutable values have **reference semantics**. Creating one allocates a single
object, and every binding, parameter, field or array element that holds it
refers to that same object. A change made through one reference is visible
through all of them:

<!-- run -->
```kotlin
type Account = Account { owner : String, var balance : Int }

fun deposit(account, amount) {
    account.balance = account.balance + amount
}

fun main() {
    let alice = Account { owner = "alice", balance = 10 }
    let alsoAlice = alice
    deposit(alsoAlice, 5)
    print(alice.balance)

    let xs = [1, 2]
    let ys = xs
    ys[0] = 7
    print(xs)

    let stack = [1, 2]
    let same = stack
    Vec.push(same, 3)
    print(stack)
}
```

```text
15
[7, 2]
[1, 2, 3]
```

Immutable values can never be changed, so a program cannot tell whether they
are copied or shared. The same holds for a field that is not `var`: reading
it through any reference gives the value the record was built with. A
mutable value is one object however many references hold it, and
`identical` asks whether two references hold the same one
([`Object` and `identical`](builtins.md#object-and-identical)).

Tasks running at the same time can read and assign the same `var` field, or
the same element of an array. Reading either while another task assigns it
gives a value that some assignment stored there, or the value the record or
the array was built with, with one exception. A `var` field or an array
element whose type is a tuple or a type with one constructor may be read
**torn**: what the read gives combines fields of different values stored in
it. Each of its fields is that field of some value stored there,
and the same holds of their own fields in turn, down to a field of a
primitive type or of a type with more than one constructor, which is read
whole. So a torn read always gives a value of the field's type, possibly one
no assignment stored.

<!-- check -->
```kotlin
type Vec3 = Vec3 { x : Float, y : Float, z : Float }
type Body = Body { var pos : Vec3, mass : Float }
```

A task that reads `body.pos` while another assigns
`Vec3 { x = 1.0, y = 1.0, z = 1.0 }` over `Vec3 { x = 0.0, y = 0.0, z = 0.0 }`
may see `Vec3 { x = 1.0, y = 0.0, z = 0.0 }`, and so may one that reads
`points[i]` of an `Array Vec3` while another assigns it. Where a value must
be read whole, make the reads and the assignments exclude each other, with
`System.Sync.withLock` for instance.

> **For readers new to this.** A read is *torn* when it sees part of one write
> and part of another. A field that holds a value of several parts is written
> one part at a time, and a reader that runs between those writes sees the
> parts it reaches before and after them.

Assigning a field that is not `var` is an error, and a note under it points
at the field's declaration, since that is where the fix goes:

<!-- error: cannot assign to field 'owner': it is not 'var' in 'Account' -->
```kotlin
type Account = Account { owner : String, var balance : Int }

fun main() {
    let account = Account { owner = "alice", balance = 10 }
    account.owner = "bob"
}
```

A function that assigns a field accepts every record type whose field of that
name is `var` ([Field constraints](inference.md#field-and-projection-constraints)),
so when the record's type is only known at the call, the error is reported
there:

<!-- error: cannot assign to field 'owner': it is not 'var' in 'Account' -->
```kotlin
type Account = Account { owner : String, var balance : Int }

fun rename(holder, name) {
    holder.owner = name
}

fun main() {
    rename(Account { owner = "alice", balance = 10 }, "bob")
}
```

`let` and `var` control the *binding*, not the object. A `let` binding cannot
be pointed at a different value, but if it holds a mutable object, the
object's fields can still be assigned, as `deposit` does above
([`let` and `var`](declarations.md#let-and-var)).

> **Coming from Rust.** There is no ownership or borrowing. A record with
> `var` fields behaves like a reference-counted object whose `var` fields are
> interior-mutable, and any number of references to it may write to them.

> **Coming from OCaml or F#.** `var` on a field is `mutable` on a record
> field: records are immutable unless a field says otherwise.

## Existential types

A constructor can hide the type of part of its payload. The hidden types are
listed in square brackets after the constructor's name:

<!-- run -->
```kotlin
type Shown = Shown[Show a](a)

fun main() {
    let row = [Shown(42), Shown("text"), Shown(Some(1.5))]
    for cell in row {
        match cell {
            Shown(value) -> print(show(value))
        }
    }
}
```

```text
42
text
Some(1.5)
```

`Shown[Show a](a)` says that a `Shown` holds a value of *some* type `a` that
has a `Show` instance. Each `Shown` can hold a different type, so an array of
them can mix integers, strings and options, and they all have the one type
`Shown`.

Each entry in the bracket is either a bare type variable, which hides a type
with no requirements, or a class applied to a type variable, as in `Show a`,
which hides the type and also stores that class's instance for it. A variable
in the bracket must not also be one of the type's parameters. A class in
the bracket must constrain a type the fields decide: `Hidden[Show a](Int)` is
refused as [ambiguous](inference.md#ambiguity), since building one could never
choose the instance.

**Building** an existential value is an ordinary constructor call. Its hidden
types are the types of the arguments, and the instances the bracket asks for
must exist for those types.

**Opening** an existential value is done with a constructor pattern, in a
`match` arm or a function parameter. Inside that arm or function, the hidden
type is a new type, distinct from every other type, about which the program
knows only what the bracket said: in the example above, only that `value` has
a `Show` instance. The hidden type cannot leave the place where it was opened,
so a function cannot return the unwrapped value:

<!-- error: the type 'a' hidden by 'Shown' cannot leave the 'match' arm or function that opened it -->
```kotlin
type Shown = Shown[Show a](a)

fun unwrap(s) = match s {
    Shown(value) -> value
}
```

An existential pattern may not appear in a `let`, a `var`, a `for` loop's
pattern, or among `|` alternatives.

A record constructor can be existential too. Its fields can hold functions
over the hidden type, so a value can package state together with the
operations on it:

<!-- run -->
```kotlin
type Counter = Counter[s] {
    start : s
    step : fun(s) -> s
    report : fun(s) -> String
}

fun runCounter(Counter { start, step, report }, times) {
    var state = start
    for var i = 0; i < times; i = i + 1 {
        state = step(state)
    }
    report(state)
}

fun main() {
    let ticks = Counter { start = 0, step = fun(n) = n + 1, report = show }
    let marks = Counter { start = "", step = fun(s) = s + "|", report = fun(s) = s }
    print(runCounter(ticks, 3))
    print(runCounter(marks, 3))
}
```

```text
3
|||
```

An existential record is immutable, and its fields cannot be read with `.`,
because the type of a field that mentions the hidden type has no name outside
a pattern.

> **For readers new to this.** An *existential type* is a type that is known
> to exist but whose identity is hidden: "some type `a` with a `Show`
> instance". It is the dual of a type parameter. A function with a type
> parameter must work for *every* type its caller picks, while an existential
> value was built at *one* type that its user may not know.
>
> **Coming from Rust.** `Shown[Show a](a)` is close to `Box<dyn Show>`,
> except that the hidden type is also available inside the pattern that opens
> it, so it can relate several fields to each other, as `Counter` does.
>
> **Coming from Haskell.** This is `data Shown = forall a. Show a => Shown a`,
> with the same restriction on `let`.

## Diverging expressions

Some expressions never produce a value: `return`, `break`, `continue`, a call
to `error`, and a `loop` that contains no `break`. Such an expression fits
wherever any type is expected, so it can be used in one branch of an `if` or
one arm of a `match` without disturbing the type of the other branches:

<!-- run -->
```kotlin
fun first(xs : Array Int) -> Int {
    if len(xs) == 0 { error("first of an empty array") } else { xs[0] }
}

fun main() {
    print(first([4, 5]))
}
```

```text
4
```

`error` has the type `fun(String) -> a`: its result type is a variable that
its parameter does not mention, so a call to it fits any type, just as the
keywords above do.
