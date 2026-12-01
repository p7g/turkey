# Lexical structure

A Turkey source file is UTF-8 text, and the compiler reads it as a sequence of
tokens. This chapter covers how the text is split into tokens: comments,
identifiers, keywords, literals, and the rule that decides when a line break
ends a statement.

## Source files

A source file has the extension `.gob` and holds one [module](modules.md).
Spaces, tabs and carriage returns separate tokens and are otherwise ignored.
Line breaks are different: some of them end a statement, as described
[below](#line-breaks-and-semicolons).

## Comments

A line comment starts with `--` and runs to the end of the line. A block
comment starts with `{-` and ends with `-}`, and block comments nest, so one
can comment out code that already contains one.

A line comment that starts with `--@` is a directive to `turkey`, never prose,
and one that is malformed is an error
([Expecting a finding](README.md#expecting-a-finding)).

<!-- run -->
```kotlin
-- A line comment.
{- A block comment,
   {- with another one inside, -}
   still commented out. -}
fun main() {
    print("comments are whitespace") -- trailing comment
}
```

```text
comments are whitespace
```

### Doc comments

A line comment that starts with exactly `---`, followed by a space or the end
of the line, is a *doc comment*. Doc comments on consecutive lines, each on a
line of its own, form one run. A run documents what begins on the line directly
after it:

* a top-level declaration, including an instance;
* a class's method or associated type;
* a constructor or a record field.

Directives (`--@`) on lines of their own between a run and that line are
passed over, so a run above a directive documents the declaration below it.
The first run before a module's first declaration that is not directly above
that declaration documents the module itself. `turkey doc` reads doc comments;
ordinary comments, `----` rules and block comments are never documentation.

<!-- run -->
```kotlin
--- Prints a greeting.
---
--- A bare `---` line separates paragraphs.
fun main() {
    print("documented")
}
```

```text
documented
```

A doc comment anywhere else documents nothing, and is an ordinary comment: one
cut off from its declaration by a blank line, a run between the module's
comment and its first declaration that is not directly above that declaration,
one above a statement in a body, or one that follows code on its line. The
check `detached-doc-comment` warns about each of these
([Warnings](README.md#warnings)). A run of bare `---` lines says nothing, and
documents nothing either.

## Identifiers

```ebnf
IDENT ::= [a-z_] [A-Za-z0-9_']*
CONID ::= [A-Z] [A-Za-z0-9_']*
```

The first letter decides what a name refers to:

* An **`IDENT`** starts with a lowercase letter or `_`. In an expression it
  names a variable or a function. In a pattern it binds a variable. In a type
  it is a type variable.
* A **`CONID`** starts with an uppercase letter. In an expression or a pattern
  it names a value constructor (`Some`, `True`). In a type it names a type
  constructor (`Int`, `Option`) or a class (`Eq`). Module names are `CONID`s
  too.

Identifiers are ASCII. After the first character they may contain letters,
digits, `_` and `'`, so `x'` and `count_2` are both identifiers.

`_` on its own is not a variable. In a pattern it is the wildcard
[pattern](patterns.md), which matches anything and binds nothing. In an
expression it is the parameter of a
[placeholder function](declarations.md#placeholder-functions).

Because the first letter decides, a parameter list cannot mistake a type for
a variable. In `fun(Int) -> Int = ...`, the `Int` inside the parentheses is a
constructor pattern, not a parameter's type.

## Keywords

These words are reserved and cannot be used as identifiers:

```text
as        break     class     continue  do        else      export
for       foreign   fun       if        import    in        instance
let       loop      match     module    return    type      var
while
```

`True`, `False`, `None` and `Some` are not keywords. They are constructors of
ordinary library types ([Built-in types and classes](builtins.md)). Nor is
`infix`, which begins an [operator
declaration](expressions.md#declared-operators) only at the start of a
top-level declaration and is an ordinary name everywhere else.

## Operators and punctuation

An operator is a run of these characters:

```text
!   #   $   %   &   *   +   -   /   <   =   >   @   ^   |   ~
```

The lexer takes the longest run it can, so `<=` is one token and not `<`
followed by `=`, and `x==-1` is `x`, the operator `==-`, and `1`. A run stops
before `--`, which begins a comment. Some runs the language spells itself:

```text
+   -   *   /   %   ==  !=  <   <=  >   >=  <<  >>  &   |   ^
&&  ||  !   =   ->  ~
```

`&&`, `||` and `!` are built in, and `=`, `->` and `~` are punctuation. `!`
is both the prefix "not" and the postfix [unwrap](do-notation.md#unwrapping-with-),
and only as a run of its own: `x!=y` is `x`, `!=` and `y`. The
arithmetic, comparison and bitwise operators are
[declared by the Prelude](expressions.md#operators-are-class-methods), in
groups the language fixes. `|` is also punctuation in patterns and type
declarations, where it separates alternatives. Any other run is an operator only where a module
declares it. Using one that nothing
declares is an error, and when the run splits into operators that do exist,
the message suggests the split:

<!-- error: if '==-' is more than one operator, separate them: '== -' -->
```kotlin
fun main() {
    let x = 1
    print(x==-1)
}
```

The other punctuation is

```text
:   ,   .   ..  ...  ?   ;   \   (   )   [   ]   {   }
```

What each operator means is covered under
[Expressions](expressions.md#operators).

## Literals

### Integer literals

```ebnf
INT     ::= decimal | "0x" hex ( "_"? hex )* | "0o" [0-7] ( "_"? [0-7] )*
          | "0b" [01] ( "_"? [01] )*
decimal ::= "0" | [1-9] ( "_"? [0-9] )*
hex     ::= [0-9a-fA-F]
```

An integer literal is written in decimal, or in hexadecimal, octal or binary
after the prefix `0x`, `0o` or `0b`. The prefix is lowercase; the hexadecimal
digits `a` to `f` may be either case. A single `_` may separate any two
digits, to group them: `1_000_000`, `0xFFFF_FFFF`. A `_` anywhere else, after
the prefix or at the end or next to another `_`, is an error. A literal has no
sign: `-5` is unary minus applied to `5`.

<!-- run -->
```kotlin
fun main() {
    let mask = 0xFFFF_FFFF
    print(mask)
    print(0x2A == 42)
    print(0o755)
    print(0b1010_0101)
    print(1_000_000)
}
```

```text
4294967295
True
493
165
1000000
```

A decimal literal other than `0` does not start with a zero, so `010` is an
error rather than ten or eight:

<!-- error: '010' has a leading zero -->
```kotlin
fun main() {
    print(010)
}
```

A number may not run straight into a letter, a digit or a `_`: `12abc` and
`0b102` are errors, not two tokens.

A literal's value is the number it spells, whatever base it is written in, so
`0x10` and `16` are interchangeable everywhere. An integer literal can be used
as either an `Int` or a `Float`. Which one it becomes is decided by type
inference, as described in [Numeric literals](inference.md#numeric-literals).
A literal larger than the largest `Int` is an error, even where a `Float` is
wanted. `9223372036854775808` is one past the largest `Int`:

<!-- error: integer literal '9223372036854775808' is too large for 'Int' -->
```kotlin
fun main() {
    print(9223372036854775808)
}
```

> **Coming from C or Java.** There is no `0X` prefix, and no octal literal
> with a leading zero. A hexadecimal literal is not a bit pattern: Java reads
> `0xFFFFFFFFFFFFFFFFL` as `-1`, but here it is the number 2^64 - 1, which is
> out of range. Here a literal's value decides whether it can be a `Float`,
> and a 64-bit pattern read as `-1` could be one. The largest hexadecimal
> literal is `0x7FFF_FFFF_FFFF_FFFF`.

<!-- error: integer literal '0xFFFF_FFFF_FFFF_FFFF' is too large for 'Int' -->
```kotlin
fun main() {
    print(0xFFFF_FFFF_FFFF_FFFF)
}
```

### Floating-point literals

```ebnf
FLOAT    ::= decimal ( "." digits exponent? | exponent )
exponent ::= [eE] [+-]? digits
digits   ::= [0-9] ( "_"? [0-9] )*
```

A floating-point literal is a decimal integer part followed by a fractional
part, an exponent, or both. A fractional part needs digits on both sides of
the `.`, so `1.` and `.5` are not literals. `_` separates digits here as it
does in an integer literal. A floating-point literal is always a `Float`, even
one with a whole value such as `1e3`.

<!-- run -->
```kotlin
fun main() {
    print(1.5e3)
    print(2.5E-2)
    print(1e3)
    print(6.022_140_76e23)
    print(0.1 + 0.2)
}
```

```text
1500.0
0.025
1000.0
6.02214076e+23
0.30000000000000004
```

A `.` followed by a digit continues a number only when a digit comes before
it as well. After a `.` that selects a field, digits are a
[tuple projection](expressions.md#tuple-projection), so `pair.1.0` is two
projections and not the number `1.0`. A projection's index is plain decimal,
with no prefix, separator, exponent or leading zero.

### String literals

```ebnf
STRING ::= '"' ( character | escape | hole )* '"'
escape ::= "\n" | "\t" | "\r" | "\0" | "\\" | "\"" | "\'" | "\$" | "\u{" hex{1,6} "}"
hole   ::= "${" expression "}"
```

A string literal is written in double quotes and cannot span lines; a
[multi-line string](#multi-line-strings) can. Its value is a `String`: an
immutable sequence of bytes that is always valid UTF-8
([Types](types.md#string)).

`${` opens a *hole*, which holds an expression and ends at the `}` that
matches it, so braces inside the expression nest. The expression is made of
ordinary tokens, and it may contain string literals with holes of their own.
Like the rest of the literal, a hole cannot span lines. What a hole means is
in [String interpolation](expressions.md#string-interpolation).

A `$` that is not followed by `{` is an ordinary character, so `"$5"` needs no
escape. `\$` writes a `$` anywhere, and is needed only to write `${` itself.

The escapes are:

| Escape | Character |
|---|---|
| `\n` | line feed |
| `\t` | tab |
| `\r` | carriage return |
| `\0` | NUL |
| `\\` | backslash |
| `\"` | double quote |
| `\'` | single quote |
| `\$` | dollar sign |
| `\u{H}` | the Unicode scalar value with hexadecimal code `H`, one to six digits |

`\u{...}` must name a Unicode scalar value. That excludes the surrogates
`D800` to `DFFF` and anything above `10FFFF`, and there is no escape for a raw
byte. Together these rules mean every string literal is valid UTF-8.

<!-- run -->
```kotlin
fun main() {
    print("tab:\t| quote:\" | smile:\u{1F600}")
}
```

```text
tab:	| quote:" | smile:😀
```

<!-- run -->
```kotlin
fun main() {
    let total = 5
    print("cost: $${total}, written \${total}")
}
```

```text
cost: $5, written ${total}
```

<!-- error: is a surrogate, and a character or string cannot contain one -->
```kotlin
fun main() {
    print("\u{D800}")
}
```

### Multi-line strings

```ebnf
STRING ::= '"""' newline ( indent text-line? newline )* indent '"""'
```

A multi-line string starts with `"""` at the end of a line and ends with a
`"""` that starts a line of its own, after nothing but spaces and tabs. Its
value is a `String`, like that of any string literal.

The spaces and tabs before the closing `"""` are the string's *indentation*.
Every line of text must start with exactly that indentation, the same spaces
and tabs in the same order, and the indentation is not part of the value. So
the string can be indented along with the code around it. Indentation past
the closing line's is kept. A line holding only spaces and tabs may be
indented less, and is then an empty line.

The lines of text are joined by line feeds, and the line break before the
closing `"""` is not part of the value. So the text ends in a line feed only
when its last line is empty, or ends in `\n`. A `\` at the end of a line
leaves out that line break, joining the line to the next. The other escapes
are those of a one-line string, and a `"` or `""` inside the text needs none;
write `\"""` for three quotes in a row. Every line break is a line feed in
the value, even in a file whose lines end in a carriage return and a line
feed.

Holes are those of a one-line string, and each one must end on the line it
starts on. The indentation is taken from the lines of text only, never from
the code in a hole.

<!-- run -->
```kotlin
fun main() {
    let name = "world"
    print("""
        Hello, ${name}
          ${String.codePointCount(name)} letters${String.repeat("!", 3)}
        """)
}
```

```text
Hello, world
  5 letters!!!
```

<!-- run -->
```kotlin
fun usage() -> String {
    """
    usage: greet NAME
      -l   greet at length
    """
}

fun main() {
    print(usage())
    print("""
        a \
        single line
        """)
}
```

```text
usage: greet NAME
  -l   greet at length
a single line
```

So `usage` returns the same string as the one-line literal

```
"usage: greet NAME\n  -l   greet at length"
```

Text on the line of the opening `"""` is an error, and so is a line of text
indented less than the closing `"""`:

<!-- error: this multi-line string has text on the line of its opening '"""'; start the text on the next line -->
```kotlin
fun main() {
    print("""Hello,
        world
        """)
}
```

<!-- error: this line of a multi-line string does not start with the indentation of its closing '"""' -->
```kotlin
fun main() {
    print("""
        Hello,
      world
        """)
}
```

### Character literals

```ebnf
CHAR ::= "'" ( character | escape ) "'"
```

A character literal is exactly one Unicode scalar value in single quotes,
written directly or as one of the escapes above. Its type is `Char`.

<!-- run -->
```kotlin
fun main() {
    print('a')
    print('\u{41}')
}
```

```text
a
A
```

### Other literal forms

Turkey has no boolean literal keywords. `True` and `False` are the
constructors of the library type `Bool`. The unit value is written `()`, and
an empty array is written `[]`. There is no literal syntax for `Byte`.

## Line breaks and semicolons

Turkey has no mandatory statement terminator. A line break ends a statement
when the statement looks finished and the next line looks like the start of a
new one; otherwise the line break is just whitespace. `;` always ends a
statement, so it can put several statements on one line.

Precisely, a line break is a separator when all three of these hold:

1. **The token before it can end a statement**: an identifier, a constructor
   name, a literal, `)`, `]`, `}`, `return`, `break`, `continue`, `?`, or
   `!`.
2. **The token after it can start a statement**: an identifier, a constructor
   name, a literal, `(`, `[`, `{`, `-`, `!`, `..`, `\`, `?`, or one of the
   keywords `class`, `continue`, `break`, `do`, `for`, `foreign`, `fun`, `if`,
   `import`, `instance`, `let`, `loop`, `match`, `module`, `return`, `type`,
   `var`, `while`.
3. **The innermost bracket around it is not `(` or `[`.** Inside parentheses
   and square brackets a line break never separates anything. Inside braces,
   rules 1 and 2 decide.

Blank lines count as a single line break. A run of line breaks that contains a
`;` always separates.

The rule makes common layouts work without continuation markers:

<!-- run -->
```kotlin
fun describe(n) {
    let total = n +
        1                 -- a trailing operator continues the line
    let doubled = total
        * 2               -- so does a leading binary operator
    let pair = (doubled,
                total)    -- line breaks inside ( ) are ignored
    if doubled > 10 {
        print("big")
    }
    else {                -- `else` on its own line continues the `if`
        print("small")
    }
    print(pair); print(pair.0)
}

fun main() {
    describe(5)
}
```

```text
big
(12, 6)
12
```

Two consequences are worth knowing, because they are the places where a line
break changes the meaning of a program:

* A line that starts with `-` or `!` begins a new statement, because both can
  start an expression. To continue an expression with a subtraction, end the
  previous line with the `-` instead. Every other operator, declared ones
  included, continues the line before it.
* A line that starts with `(` or `[` begins a new statement. It is not a call
  or an index applied to the line before.
* A line that starts with `?` begins a new statement, which starts with a
  [hole](expressions.md#holes). So a postfix [`?`](do-notation.md) must be on
  the same line as its operand.
* A line that ends in `!` ends the statement there, because a postfix
  [`!`](do-notation.md#unwrapping-with-) can end one. So a prefix `!` must
  be on the same line as its operand:

<!-- error: expected an expression -->
```kotlin
fun main() {
    let ready = !
        True
}
```

In a record literal, record pattern or record declaration, a line break that
separates is a field separator, so commas between fields are optional when
each field is on its own line ([Records](types.md#records)).
