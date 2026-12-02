# Modules

A Turkey program is a set of modules, one per source file. A module decides
which of its names other modules may use, and imports the names it needs from
other modules. This chapter covers export declarations, imports,
how names are resolved, and the entry point.

## Modules and files

Each `.gob` file is one module, and a module's name is its path: the file
`Shapes/Circle.gob` is the module `Shapes.Circle`, and `import Shapes.Circle`
loads it. The compiler looks for the file first relative to the directory of
the program's entry file, then in the standard library: the directory
`$TURKEY_LIB` names, or without it the nearest `lib` directory holding
`Prelude.gob` in the directory of the compiler's own executable or one above
it, with symbolic links in the executable's path resolved. The working
directory is not searched. Moving a file renames the module, and every import
of it has to change with it.

The path is spelled exactly as the name is, letter case included, even where
the filesystem ignores case, as macOS's usually does. A file whose name
differs only in case is not the module, so a program finds the same modules on
every system:

<!-- module: Shapes/circle.gob -->
```kotlin
export (area)

fun area(r : Int) -> Int = 3 * r * r
```

<!-- error: cannot find module 'Shapes.Circle': 'Shapes/circle.gob' differs from its name only in case -->
```kotlin
import Shapes.Circle (area)

fun main() {
    print(area(2))
}
```

That order is for the imports a program's own modules write. An import
written in a standard library module is looked for in the standard library
alone, so nothing beside the entry file can take the place of a module the
library uses. A program's module may therefore have the name of a standard
library module. The program's modules then import the program's file, the
library's modules import the library's, and the two are different modules:

<!-- module: Data/Int.gob -->
```kotlin
export (double)

fun double(n : Int) -> Int = n + n
```

<!-- run -->
```kotlin
import Data.Int

fun main() {
    print(Int.toString(Data.Int.double(21)))
}
```

```text
42
```

`Data.Int` is the program's module there, and it has no `toString`.
`Int.toString` is the standard library's: the qualifier `Int` comes with
[the Prelude](#the-prelude), which is a standard library module.

The file the compiler is given is the **entry module**, and the program
starts there ([The entry point](#the-entry-point)). The entry module is called `Main`,
whatever its file is called, and no module may import it: neither as `Main`
nor by the name its file would have as an ordinary module: beside an entry
`Tool.gob`, `import Tool` is an error. So each file of a program is exactly
one module, with one name.

<!-- error: 'Main' is the entry module, and the entry cannot be imported -->
```kotlin
import Main

fun main() {
    print("hello")
}
```

> **Coming from Haskell:** a file's path is its module's whole name, so there
> is no `module Shapes.Circle where` to keep in step with it, and the entry
> module is `Main` without saying so.

The standard library's `Turkey.*` modules are the implementation itself -- the
collector, the allocator, the program's startup -- and a program may not import
them. Only other standard library modules can. A program's own modules are
its own, whatever they are called: `Turkey/Shapes.gob` beside the entry file is
an ordinary module. The library module `Turkey` itself is not one of them, and
a program may import it ([The Prelude](#the-prelude)).

<!-- error: 'Turkey.Heap' is part of the implementation, and only the standard library may import it -->
```kotlin
import Turkey.Heap as Heap

fun main() {
    print(Heap.heapObjects())
}
```

Modules may import each other, directly or through other modules. Modules
that import each other in a cycle are checked together, so a function in one
may call a function in another, and a type in one may mention a type in
another, in either direction:

<!-- module: Even.gob -->
```kotlin
export (isEven)
import Odd (isOdd)

fun isEven(n : Int) -> Bool = if n == 0 { True } else { isOdd(n - 1) }
```

<!-- module: Odd.gob -->
```kotlin
export (isOdd)
import Even (isEven)

fun isOdd(n : Int) -> Bool = if n == 0 { False } else { isEven(n - 1) }
```

<!-- run -->
```kotlin
import Even (isEven)

fun main() {
    print(isEven(10))
}
```

```text
True
```

Each module in a cycle still sees only what it imports: a type imported without
its constructors is [abstract](#export-declarations) there, whichever module
declares it.

Top-level bindings are initialized in [dependency
order](declarations.md#top-level-bindings) across the whole cycle, the same way as
within one module. So values in different modules may not depend on each other
in a cycle either:

<!-- module: Width.gob -->
```kotlin
export (width)
import Height (height)

let width = height * 2
```

<!-- module: Height.gob -->
```kotlin
export (height)
import Width (width)

let height = width / 2
```

<!-- error: only functions can be mutually recursive -->
```kotlin
import Width (width)

fun main() {
    print(width)
}
```

A name a module exports must be declared somewhere. Two modules that each export
a name as the other's, without either declaring it, export nothing by that
name.

## Export declarations

**Syntax**

```ebnf
export-decl ::= "export" "(" (export ("," export)*)? ")"
modname     ::= CONID ("." CONID)*
export      ::= IDENT                          -- a function or value
              | CONID                          -- a type without its constructors, or a class
              | CONID "(" ".." ")"             -- a type with all its constructors
              | CONID "(" CONID ("," CONID)* ")"
              | "(" OPERATOR ")"                -- a declared operator
              | "module" modname               -- a qualifier, and the module it names
              | "module" modname import-list   -- names from the module behind a qualifier
              | ".."                           -- everything the module declares
```

A module that other modules import starts with an export declaration, which
lists what it **exports**. Only exported names can be used from other modules,
whether bare or [qualified](#qualified-names). `..` stands for everything
the module itself declares, though not what it imports, so `export (..)`
exports all of that, and `export ()` exports nothing. `..` may stand beside
other entries, which then add what the module passes on from its imports.

The declaration comes first in the file, before any import, and it does not
name the module: its [path](#modules-and-files) does.

<!-- module: Inventory.gob -->
```kotlin
export (Item, restock, describe)

type Item = Item { name : String, count : Int }

fun restock(name, count) = Item { name, count = clamp(count) }

fun describe(item : Item) = item.name + " x" + show(item.count)

fun clamp(n) = if n < 0 { 0 } else { n }
```

<!-- run -->
```kotlin
import Inventory (restock, describe)

fun main() {
    print(describe(restock("bolts", 12)))
}
```

```text
bolts x12
```

`clamp` is not exported, so `Main` cannot call it, neither as `clamp` nor as
`Inventory.clamp`:

<!-- module: Inventory.gob -->
```kotlin
export (Item, restock, describe)

type Item = Item { name : String, count : Int }

fun restock(name, count) = Item { name, count = clamp(count) }

fun describe(item : Item) = item.name + " x" + show(item.count)

fun clamp(n) = if n < 0 { 0 } else { n }
```

<!-- error: 'Inventory.clamp' is not defined -->
```kotlin
import Inventory

fun main() {
    print(Inventory.clamp(-1))
}
```

Only the [entry module](#modules-and-files) may leave the declaration out,
since nothing can import it. Importing a module that has none is an error:

<!-- module: Scratch.gob -->
```kotlin
fun helper() -> Int = 1
```

<!-- error: module 'Scratch' is imported but has no export declaration -->
```kotlin
import Scratch

fun main() {
    print(helper())
}
```

`export (..)` is the shortest declaration that makes it importable:

<!-- module: Scratch.gob -->
```kotlin
export (..)

fun helper() -> Int = 1
```

<!-- run -->
```kotlin
import Scratch

fun main() {
    print(Scratch.helper())
}
```

```text
1
```

> **Coming from Haskell:** a module with no export list exports everything
> in Haskell. Here every module that is imported says what it exports, and
> `export (..)` is how it says "everything".
>
> **Coming from Rust:** a declaration is private unless the export list names
> it, much as an item is private without `pub`; the list is in one place at
> the top of the file rather than on each item.

**Types.** Exporting `T` exports the type but not its constructors. Other
modules can then use `T` in types and receive and pass `T` values, but cannot
build one with a constructor, take one apart with a pattern, or read or assign
its record fields. Field access requires the constructor to be in scope,
including through a qualified import. This is how a
module makes a type *abstract*, so that only its own functions can create
values of it. `T(..)` exports the type and all its constructors.

<!-- module: Sealed.gob -->
```kotlin
export (Token, make)
type Token = Token { value : Int }
fun make(n : Int) -> Token = Token { value = n }
```

<!-- error: cannot access field 'value' of abstract type 'Token' -->
```kotlin
import Sealed
fun reveal() = Sealed.make(3).value
```

<!-- module: Sealed.gob -->
```kotlin
export (Token, make)
type Token = Token { value : Int }
fun make(n : Int) -> Token = Token { value = n }
```

<!-- error: does not export constructor 'Token' of type 'Token' -->
```kotlin
import Sealed (Token(..))
```

**Classes.** Exporting `C(..)` exports a class and its methods. Exporting `C`
alone exports the class without its methods, so other modules can name it in
constraints but cannot call its methods.

### Exporting a qualifier

`module Q` in an export list exports the [qualifier](#qualified-names) `Q`,
and with it the whole module `Q` names. `Q` is a qualifier in scope in the
exporting module, spelled as that module would write it in front of a name:
after `import Data.Set as Set` it is `module Set`, after `import Deque` it
is `module Deque`, and after `import Net.HTTP` it is `module Net.HTTP`. A
module's importers can then write `Set.union` without importing `Data.Set`
themselves.

This is how a program gives its files one module to import for everything
they share. Here `Kit` hands out a helper of its own and two library modules:

<!-- module: Kit.gob -->
```kotlin
export (words, module Set, module Deque)

import Data.Set as Set
import Deque

fun words(line : String) -> Vec String = String.split(line, " ")
```

<!-- run -->
```kotlin
import Kit (..)

fun main() {
    let seen : Set.Set String = Set.new()
    let queue = Deque.new(4)
    for word in words("to be or not to be") {
        if !Set.contains(seen, word) {
            Set.add(seen, word)
            Deque.pushBack(queue, word)
        }
    }
    print(Deque.toArray(queue))
}
```

```text
["to", "be", "or", "not"]
```

The rules:

* **The qualifier is in scope.** `module Q` names a qualifier, never a file,
  so a module passes on only what it can already write: a qualifier from one
  of its imports, or one the [Prelude](#the-prelude) gives every module, such
  as `Vec`.
* **It names one module.** If two imports share the qualifier, exporting it is
  an error. A qualifier that is not in scope is an error too.
* **The whole module comes with it.** There is no way to export part of a
  module under its qualifier. To pass on only some of its names, pass them on
  unqualified, as [the next section](#passing-on-a-modules-contents)
  describes.
* **`..` exports no qualifiers**, since it covers only what the module itself
  declares.
* **The module stays what it is.** `Set.union` reached through `Kit` is
  the same function as `Data.Set.union`, and an error message about it names
  `Data.Set`. Reaching one declaration by two routes is never a conflict.

A qualifier that an import brought is in scope like any other, so a module can
export a qualifier it received from another module's export.

Without an alias, `import Data.Set` gives the qualifier `Data.Set` and no
`Set`, so there is nothing for `module Set` to name:

<!-- module: Kit.gob -->
```kotlin
export (module Set)

import Data.Set
```

<!-- error: module 'Kit' exports 'module Set', but no qualifier 'Set' is in scope here -->
```kotlin
import Kit

fun main() {
    print(1)
}
```

### Passing on a module's contents

With a list after it, `module Q (...)` exports names from the module behind
the qualifier `Q`, unqualified, as if the importer had imported that module
with the same list. `module Q (..)` passes on everything the module exports,
and `module Q (a, T(..))` the names listed. The exporting module does not
have to import those names bare: the qualifier is enough.

<!-- module: Shapes.gob -->
```kotlin
export (Shape(..), area, name)

type Shape = Circle(Int) | Square(Int)

fun area(s : Shape) -> Int = match s {
    Circle(r) -> 3 * r * r
    Square(side) -> side * side
}

fun name(s : Shape) -> String = match s {
    Circle(_) -> "circle"
    Square(_) -> "square"
}
```

<!-- module: Kit.gob -->
```kotlin
export (.., module Set, module Shapes (..), module Data.Int (gcd))

import Data.Set as Set
import Shapes
import Data.Int

fun name(s : Shapes.Shape) -> String = "a " + Shapes.name(s)
```

<!-- run -->
```kotlin
import Kit (..)

fun main() {
    let sizes : Set.Set Int = Set.new()
    Set.add(sizes, gcd(area(Square(4)), area(Circle(2))))
    print(Set.elements(sizes))
    print(name(Circle(1)))
}
```

```text
[4]
a circle
```

`Kit` exports its own `name` through `..`, the qualifier `Set`, everything
`Shapes` exports, and `gcd` from `Data.Int`.

The list is written as an [import's list](#imports) is, and means what it
means there:

* `..` stands for every export of the module, **its exported qualifiers
  included**, so passing on a module's contents passes on the qualifiers it
  hands out.
* Beside `..`, `x as _` withholds a name: `module Shapes (name as _, ..)`.
* `x as y` passes a name on under a new one, with or without `..`. A rename
  keeps the name's case, and an operator cannot be renamed.
* `T` passes on a type alone, `T(..)` its constructors too, and `C(..)` a
  class with its methods. `T(..) as U` renames the type, and its constructors
  keep their names.
* `module X` in the list passes on a qualifier the module exports.

A passed-on name is the declaration it was where it was defined, renamed or
not. Reaching it by two routes is not a conflict, and an error message names
the module that declares it, by the name it has there.

Here `Kit` passes on `area` as `size` and the type `Shape` as `Form`:

<!-- module: Shapes.gob -->
```kotlin
export (Shape(..), area)

type Shape = Circle(Int) | Square(Int)

fun area(s : Shape) -> Int = match s {
    Circle(r) -> 3 * r * r
    Square(side) -> side * side
}
```

<!-- module: Kit.gob -->
```kotlin
export (module Shapes (area as size, Shape(..) as Form))

import Shapes
```

<!-- run -->
```kotlin
import Kit (..)

fun larger(a : Form, b : Form) -> Form = if size(a) > size(b) { a } else { b }

fun main() {
    print(size(larger(Circle(2), Square(3))))
}
```

```text
12
```

**Which declaration a name means.** One name is exported as one
declaration, and the entries are read in this order:

1. An entry that names a declaration, and `..` for the module's own.
2. A `module Q (...)` entry whose list names the name. A rename names its
   new name, also beside a `..`.
3. A `module Q (...)` entry whose `..` covers the name.

A `..` in a `module` entry gives way silently to anything before it. Above,
`Kit` declares `name` and exports it through the first `..`, so the `name`
it exports is its own and not the one `Shapes` exports, and nothing has to
be withheld to say so. Only what the module *exports* counts: had `Kit`
written `export (module Shapes (..))`, its importers would get the `name`
that `Shapes` exports, while inside `Kit` the name would still mean `Kit`'s
own.

Everywhere else, two entries that export different declarations under one
name are an error. That covers a list that names a name the module already
exports otherwise, as `export (.., module Shapes (name))` would above, and
two `..` entries that both cover it:

<!-- module: Shapes.gob -->
```kotlin
export (area)

fun area(side : Int) -> Int = side * side
```

<!-- module: Rooms.gob -->
```kotlin
export (area)

fun area(width : Int, depth : Int) -> Int = width * depth
```

<!-- module: Kit.gob -->
```kotlin
export (module Shapes (..), module Rooms (..))

import Shapes
import Rooms
```

<!-- error: 'area' is exported as two different declarations, 'Shapes.area' and 'Rooms.area' -->
```kotlin
import Kit

fun main() {
    print(1)
}
```

Here `module Rooms (area as _, ..)` settles it for `Shapes`, and
`module Rooms (area)` beside `module Shapes (..)` settles it for `Rooms`.

## Imports

**Syntax**

```ebnf
import ::= "import" modname ("as" CONID)? import-list?
import-list ::= "(" (entry ("," entry)*)? ")"
entry  ::= item ("as" (IDENT | CONID | "_"))? | ".."
item   ::= IDENT | CONID | CONID "(" ".." ")"
         | CONID "(" CONID ("," CONID)* ")"
         | "(" OPERATOR ")"
         | "module" modname
```

| Import | Brings into scope |
|---|---|
| `import Geometry` | every export, qualified only: `Geometry.area`, not `area` |
| `import Geometry as G` | every export, qualified as `G.area` |
| `import Geometry (area, Point(..))` | the listed names bare, and every export qualified |
| `import Geometry (..)` | every export, both bare and qualified |
| `import Geometry (area as size)` | `area` under the bare name `size`, and every export qualified |
| `import Geometry (area as _, ..)` | every export bare except `area`, and every export qualified |
| `import Geometry as G (area)` | `area` bare, and every export qualified as `G.area` |
| `import Geometry ()` | the same as `import Geometry`: no bare names, every export qualified |
| `import Kit (module Set)` | the qualifier `Set` that `Kit` exports, and every export qualified |

An import always brings the module's qualified names, `Geometry.area`, or
`G.area` under an alias, and they are every export the module has. An alias
replaces the module's name as the qualifier rather than adding to it, so
after `import Geometry as G` there is no `Geometry.area`. The list chooses only
which bare names come too. Every import also loads the module, and its
instances with it.

`..` in a list stands for every export the other entries do not name, and may
appear once. Beside it an entry only renames (`x as y`) or withholds
(`x as _`): `import Geometry (area, ..)` is an error, since `..` already
brings `area`. A rename keeps a name's case, so a value is renamed to a
lowercase name and a type, class or constructor to a capitalized one.
`Point(..) as _` withholds the type and its constructors together, and
`C(..) as _` a class and its methods; `Point as _` withholds the type alone.

A [qualifier the module exports](#exporting-a-qualifier) is one more name
the list selects, written `module Q` as the export list writes it. `..`
brings every exported qualifier, `module Set` picks one, `module Set as S`
brings it under the name `S`, and `module Set as _` beside `..` withholds it.
An import with no list, or with `()`, brings none. Whatever the list says,
the import's own qualifier reaches them all: `Kit.Set.union` is a name after
any import of `Kit`, as [Qualified names](#qualified-names) describes.

Renaming and withholding are for bare names that collide. Here two modules
both export `parse`, and the second import withholds its `parse`, which is
then written `Csv.parse`:

<!-- module: Json.gob -->
```kotlin
export (Value(..), parse)

type Value = Number(Int) | Text(String)

fun parse(s : String) -> Value = match Int.parse(s) {
    Some(n) -> Number(n)
    None -> Text(s)
}
```

<!-- module: Csv.gob -->
```kotlin
export (parse, width)

fun parse(line : String) -> Vec String = String.split(line, ",")

fun width(row : Vec String) -> Int = len(row)
```

<!-- run -->
```kotlin
import Json (..)
import Csv (parse as _, ..)

fun describe(v : Value) -> String = match v {
    Number(n) -> "number " + show(n)
    Text(s) -> "text " + s
}

fun main() {
    print(describe(parse("42")))
    print(width(Csv.parse("a,b,c")))
}
```

```text
number 42
3
```

`import Csv (parse as parseRow, ..)` would bring it bare as `parseRow`
instead.

In a selective import, `T` brings in the type alone, `T(..)` requests its
constructors too, and `T(A, B)` requests the named constructors. Each requested
constructor must be exported by the imported module and belong to `T`. A type
and a constructor can share a spelling; importing the type alone does not
import that constructor.

<!-- module: Temperature.gob -->
```kotlin
export (toFahrenheit, toCelsius)

fun toFahrenheit(c) = c * 9.0 / 5.0 + 32.0

fun toCelsius(f) = (f - 32.0) * 5.0 / 9.0
```

<!-- run -->
```kotlin
import Temperature as T

fun main() {
    print(T.toFahrenheit(100.0))
    print(T.toCelsius(212.0))
}
```

```text
212.0
100.0
```

Instances are not imported or exported. Every instance in the program is
available everywhere ([Coherence](classes.md#coherence)).

### Operators in imports

A [declared operator](expressions.md#declared-operators) is exported by
writing it in parentheses, `export ((</>))`, and `export (..)` exports every
operator the module declares. The operator's target does not have to be
exported too: a use of the operator calls it all the same.

An operator has no qualified spelling, so an import that does not name it
does not bring it. It comes in only through an import list, as `(</>)` or
with `..`, and `(</>) as _` beside `..` withholds it. It cannot be renamed; a
module that wants another spelling declares its own operator with `infix`.
The Prelude's operators, such as `<>` and `|>`, come in with the implicit
Prelude import like its other names.

<!-- module: Path.gob -->
```kotlin
export ((</>))

infix Combine (</>) = joinPath

fun joinPath(dir : String, name : String) -> String = dir + "/" + name
```

<!-- run -->
```kotlin
import Path ((</>))

fun main() {
    print("usr" </> "local" </> "bin")
}
```

```text
usr/local/bin
```

Without the list, `</>` is not in scope:

<!-- module: Path.gob -->
```kotlin
export ((</>))

infix Combine (</>) = joinPath

fun joinPath(dir : String, name : String) -> String = dir + "/" + name
```

<!-- error: the operator '</>' is not imported; 'Path' exports it -->
```kotlin
import Path

fun main() {
    print("usr" </> "bin")
}
```

An operator follows the [name resolution](#name-resolution) rules for bare
names: the module's own `infix` declaration shadows an imported one, and two
imports that bring distinct declarations of one operator make every use of it
an error. The compiler does not pick one by the operands' types, since that
would also pick a precedence group. An operator a module passes on with its
export list is the same declaration, and importing it by both routes is not
ambiguous.

### Qualified names

A name from another module can be written with a **qualifier** in front.
An import gives one qualifier, which is the module's name,
`Temperature.toCelsius`, or the alias from `as`, `T.toCelsius`. A module name
with dots is written in full: `Shapes.Circle.area`. An import's list can bring
more: the [qualifiers the module exports](#exporting-a-qualifier).

Qualified names work for functions, for types (`T.Token` in a type), and for
constructors in expressions and [patterns](patterns.md#constructor-patterns)
alike: `G.Point(1, 2)` builds a point and `G.Point(x, y)` takes one apart.

<!-- module: Geometry.gob -->
```kotlin
export (Point(..), origin)

type Point = Point(Int, Int)

fun origin() = Point(0, 0)
```

<!-- run -->
```kotlin
import Geometry as G

fun distanceFromOrigin(p) {
    let G.Point(x, y) = p
    x + y
}

fun main() {
    print(distanceFromOrigin(G.Point(3, 4)))
    print(distanceFromOrigin(G.origin()))
}
```

```text
7
0
```

**Through an exported qualifier.** A qualifier reaches everything its module
exports, and that includes the qualifiers it exports. So a dotted name is read
a step at a time: in `Kit.Shapes.area`, `Kit` is a qualifier in scope,
`Shapes` is a qualifier `Kit` exports, and `area` is a name the module behind
it exports. No import list is needed for this, and an alias works as it does
for any other name:

<!-- module: Shapes.gob -->
```kotlin
export (Shape(..), area)

type Shape = Circle(Int) | Square(Int)

fun area(s : Shape) -> Int = match s {
    Circle(r) -> 3 * r * r
    Square(side) -> side * side
}
```

<!-- module: Kit.gob -->
```kotlin
export (module Shapes)

import Shapes
```

<!-- run -->
```kotlin
import Kit as K

fun grow(s : K.Shapes.Shape) -> K.Shapes.Shape = match s {
    K.Shapes.Circle(r) -> K.Shapes.Circle(r + 1)
    K.Shapes.Square(side) -> K.Shapes.Square(side + 1)
}

fun main() {
    print(K.Shapes.area(grow(K.Shapes.Square(2))))
}
```

```text
9
```

An exported qualifier with dots is one step. Here `Kit` exports the
qualifier `Data.Int`, so the name is `Kit.Data.Int.gcd`:

<!-- module: Kit.gob -->
```kotlin
export (module Data.Int)

import Data.Int
```

<!-- run -->
```kotlin
import Kit

fun main() {
    print(Kit.Data.Int.gcd(12, 18))
}
```

```text
6
```

A name is only read this way where it is written, so two modules may export
each other as qualifiers. If `A` exports `module B` and `B` exports
`module A`, then `A.B.A.x` is `A`'s `x`.

Only an `import` makes the compiler look for a file. `Kit.Shapes` above is
the module `Shapes`, and a file `Kit/Shapes.gob` would play no part unless the
same module also wrote `import Kit.Shapes`. Then `Kit.Shapes.area` could be
read both ways, and the rule is the one for any name with two meanings
([Name resolution](#name-resolution)): it is an error to use it if the two
modules export different declarations called `area`, and it is that
declaration if only one of them exports an `area`, or if both are the same
module.

### The Prelude

Every module that writes no import of `Prelude` imports it implicitly, as
`import Prelude (..)` would: it gets the Prelude's bare names and the
qualifiers the Prelude exports, such as `Vec` and `String`. See
[The Prelude](builtins.md#the-prelude) for what it provides.

An explicit import of `Prelude` replaces the implicit one and brings what
any import with that list brings. `import Prelude (print)` brings `print` and
none of the Prelude's qualifiers, and a list names the qualifiers it wants.
Every one stays reachable through the qualifier `Prelude`:

<!-- run -->
```kotlin
import Prelude (print, module String)

fun main() {
    print(String.join(["a", "b"], "-"))
    print(Prelude.Int.toString(2))
}
```

```text
a-b
2
```

`import Prelude ()` is the one exception: it imports nothing from the Prelude
at all, the qualifier `Prelude` included, where `()` after any other module
still brings its qualifier.

<!-- run -->
```kotlin
import Prelude ()
import System.IO (print)

fun main() {
    print("only print is in scope")
}
```

```text
only print is in scope
```

The standard library's Prelude exports nothing of its own. It is
`export (module Turkey (..))`, and the library module `Turkey` holds every
name and qualifier it passes on.

The implicit import is an import of the module `Prelude`, and that module is
found as any other is. A program with a `Prelude.gob` beside its entry file
gives its own modules that module in place of the standard library's, and the
standard library's modules keep theirs. A module named `Prelude` has no
implicit import itself, so a program's Prelude imports `Turkey`.
`import Turkey (..)` alone brings both the names its own declarations use and
the qualifier `Turkey` that `module Turkey (..)` names. Write the import
without a list as well, as below, so that the qualifier does not depend on
the list.

A program's `Prelude.gob` is the module `Prelude` when it is the file the
compiler is given, too, and not `Main`.

<!-- module: Prelude.gob -->
```kotlin
export (.., module Turkey (..), module Set)

import Turkey
import Turkey (..)
import Data.Set as Set

fun lines(text : String) -> Vec String = String.split(text, "\n")
```

<!-- run -->
```kotlin
fun main() {
    let seen = Set.new()
    for line in lines("b\na\nb") {
        Set.add(seen, line)
    }
    print(len(Set.elements(seen)))
}
```

```text
2
```

A program's Prelude that passes on less leaves the program's modules without
what it omits. That includes what syntax is written in: an operator is a name
a module has to be given, and `for`, indexing, indexed assignment and
negation call the class methods `iter`, `get`, `set` and `neg`, which have to
be in scope.

<!-- module: Prelude.gob -->
```kotlin
export (print)

import Turkey (print)
```

<!-- error: 'iter' is not defined -->
```kotlin
fun main() {
    for word in ["a", "b"] {
        print(word)
    }
}
```

A qualifier that an import gives, by its name, by its alias, or from its
list, replaces the Prelude's qualifier of the same name entirely. After
`import Deque as Vec`, `Vec.pushBack` is `Deque.pushBack`, and `Vec.sort` is
not defined, because `Deque` exports no `sort`:

<!-- error: 'Vec.sort' is not defined -->
```kotlin
import Deque as Vec

fun main() {
    let queue = Vec.fromArray([3, 1, 2])
    Vec.pushBack(queue, 0)
    print(Vec.sort(queue))
}
```

### The Target module

The library module `Target` says which platform the program is being compiled
for. `Target.os` is the operating system, of type `OS`, and `Target.arch` the
processor architecture, of type `Arch`. Each type lists only the targets the
compiler knows: `OS` has the constructors `Darwin`, `Linux` and `Wasi`, and
`Arch` the constructors `Arm64` and `Wasm32`. The compiler's `--target` option
chooses among them. Its value is spelled `arch-os`: `arm64-darwin`,
`arm64-linux` or `wasm32-wasi`, and the default is the platform the compiler
itself runs on. The two arm64 targets produce an executable. `wasm32-wasi`
produces a WebAssembly module, `main.wasm` for `main.gob`, which a WASI host
such as `wasmtime run main.wasm` runs. The wasm backend does not compile every
operation yet: a function that uses one it cannot is built as a trap, and the
build warns how many there are. Tasks run on `wasm32-wasi`, all of them on the
program's one thread.

```sh
turkey build --target arm64-linux main.gob
```

Code that differs by platform is an ordinary `match`. The signal for a bus
error is 10 on macOS and 7 on Linux, so `sigbus()` is one or the other
depending on the target, and the program prints the same on both. The match
still needs an arm for `Wasi`, which has no signals:

<!-- run -->
```kotlin
import Target (OS(..))
import Target as Target

fun sigbus() -> Int = match Target.os {
    Darwin -> 10
    Linux -> 7
    Wasi -> -1
}

fun describe(signal : Int) -> String =
    if signal == sigbus() { "bus error" } else { "signal " + Int.toString(signal) }

fun main() {
    print(describe(sigbus()))
    print(describe(2))
}
```

```text
bus error
signal 2
```

Two rules make this the way to write such code:

* **Every arm is checked, on every build.** The arms for other targets are
  resolved and type-checked like any others, and when a target is added to
  `OS`, every `match Target.os` that does not handle it becomes a
  [non-exhaustive match](patterns.md#exhaustiveness) error. The compiler lists
  every place a new target has to be taught about.
* **Only the chosen target's arm is compiled.** `Target.os` and `Target.arch`
  are known while compiling, so a `match` on either keeps only the arm that
  matches. An arm for another target may call a
  [`foreign`](declarations.md#foreign-functions) function that does not
  exist on this one, and the program still links.

Exhaustiveness treats `OS` and `Arch` like any other type, so a `match` that
forgets a target is an error whichever target is being compiled for:

<!-- error: this match is not exhaustive; 'Linux' is not handled -->
```kotlin
import Target (OS(..))
import Target as Target

fun sigbus() -> Int = match Target.os {
    Darwin -> 10
}

fun main() {
    print(sigbus())
}
```

> **Coming from Rust:** `#[cfg(target_os = "linux")]` removes the item before
> it is checked, so code for another platform can be broken without anyone on
> this one noticing. Nothing here is removed before checking.
>
> **Coming from Zig:** Zig skips analysis of the branch not taken on
> `builtin.os.tag`. Here the branch not taken is analyzed and then not
> compiled.

## Name resolution

Within a module, a name is looked up in this order, and the first match wins:

1. local variables, from the innermost scope outward;
2. the module's own top-level declarations;
3. names brought in by imports;
4. names from the Prelude.

So a module's own declaration **shadows** an imported name of the same
spelling, and an import shadows the Prelude. A module can define its own
`print` or `map`, and its own type called `Option`; the operators, `for`
loops, indexing, `?` and `!` still use the Prelude's classes and types.

<!-- run -->
```kotlin
fun print(message : String) -> Unit = write(">> " + message + "\n")

fun main() {
    print("shadowed")
}
```

```text
>> shadowed
```

When two explicit imports provide different declarations with the same bare
name, using that name is an ambiguity error naming both declarations. Import
order does not choose one. Use distinct qualified spellings to select one; a
local binding or a declaration in the current module can still shadow both.
Importing the same declaration through more than one route is unambiguous.

<!-- module: First.gob -->
```kotlin
export (label)
fun label() -> String = "first"
```

<!-- module: Second.gob -->
```kotlin
export (label)
fun label() -> String = "second"
```

<!-- error: 'label' is ambiguous: it is imported as 'First.label' and 'Second.label' -->
```kotlin
import First (label)
import Second (label)
fun main() { print(label()) }
```

Qualifiers follow the same rule. Two imports may give one qualifier
different modules, by sharing an alias or by bringing exported qualifiers of
the same name. A name written with that qualifier is looked up in each of
them. It is ambiguous if they export different declarations for it, and the
error names each declaration by the module that declares it:

<!-- module: Kit.gob -->
```kotlin
export (module Set)

import Data.Set as Set
```

<!-- error: 'Set.new' is ambiguous: it is imported as 'Data.Set.new' and 'Deque.new' -->
```kotlin
import Kit (..)
import Deque as Set

fun main() {
    let queue = Set.fromArray([1, 2])
    Set.pushBack(queue, 3)
    print(len(Set.new(4)))
}
```

`Set.pushBack` is not ambiguous there, since only `Deque` exports it.

## The entry point

A program starts by running the top-level bindings of the entry module and of
every module it imports, and the entry module's
[top-level statements](declarations.md#top-level-statements), in the
[initialization order](declarations.md#initialization-order). A program can be
nothing but statements:

<!-- run -->
```kotlin
let name = "world"
print("hello, " + name)
```

```text
hello, world
```

Then, if the entry module declares a function `main`, the program calls it.
Statements and `main` can share a file, and the statements run first:

<!-- run -->
```kotlin
let greeting = "hello"
print("starting")

fun main() {
    print(greeting)
}
```

```text
starting
hello
```

A `main` that an import brings in is not called. `main` must be declared with
`fun`, and must have type `fun() -> Unit`. Any other type is an error at
`main`'s definition:

<!-- error: 'main' has type 'fun() -> String', and the entry point must have type 'fun() -> Unit' -->
```kotlin
fun main() = "hello"
```

A `main` whose body only panics, such as `fun main() = error("todo")`, is
accepted, since a call to `error` fits the type `Unit`.

The program's command-line arguments are available from the library as
`System.Env.args()`, and `System.Env.exit(status)` ends the program with an
exit status ([Exit status](runtime-errors.md#exit-status)).

<!-- run -->
```kotlin
import System.Env

fun main() {
    let arguments = System.Env.args()
    print(len(arguments))
}
```

```text
0
```
