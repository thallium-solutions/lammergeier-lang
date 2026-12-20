# Lammergeier Lang — Syntax Reference

A typed programming language that compiles to Go. Combines Python-like readability with Go's performance and type safety. Uses C-style `{}` blocks and the `func` keyword. File extension: `.lam`.

What the compiler guarantees about the programs it accepts, which run-time faults are Lam exceptions and the deliberate limits (64-bit wrapping ints, a missing typed-dict key read as zero, `go!` blocks) are in [Safety](#/docs/safety).

---

## Start Here: Guided Tour

Lammergeier is easiest to learn if you think in three layers:

1. **Lam syntax** for day-to-day code: Python-like expressions,
   explicit typed APIs, braces for blocks, and Go-backed runtime
   semantics.
2. **Stdlib classes** for batteries-included work: `Math`, `Strings`,
   `Json`, `Db`, `DataFrame`, `Result`, and the rest of `lib/`. The Vulture
   `Server` lives in the separately installed `@lam/vulture` package.
3. **`go!` interop** for the rare cases where you need exact Go
   syntax, Go packages, type assertions, or low-level concurrency.

The smallest useful file is a `main` function:

```lammergeier
func main() {
    name: str = "Lammergeier"
    count: int = 3
    for i in range(count) {
        print(f"{i}: hello, {name}")
    }
}
# Output:
# 0: hello, Lammergeier
# 1: hello, Lammergeier
# 2: hello, Lammergeier
```

Compile and run it with:

```bash
lamc app.lam --run
```

### Program Shape

Source files contain imports, raw Go blocks, constants, functions,
classes, interfaces, and top-level statements. Application entry is
`func main()`. Library modules expose classes or functions and need no
`func main()` (an empty one is allowed). The `main` of an imported module
is not part of the importing program, so a module can also be a runnable
program: its `main` (and the Go imports only it uses) is left out when it
is imported.

```lammergeier
from lamstrings import Strings
from lamconv import Conv
from lamerrors import Result, Error

const AppName: str = "orders"

func normalizeSku(s: str) -> str {
    return Strings.toUpper(Strings.trim(s))
}

func parseQty(raw: str) -> Result[int] {
    if raw == "" {
        return Result.Err(Error("ValidationError", "quantity is required"))
    }
    parsed: Result[int] = Conv.parse(raw)
    return parsed
}

func main() {
    print(f"{AppName}: {normalizeSku(' ab-10 ')}")
}
```

### Choosing Types

Use concrete types at module boundaries and public functions. Use the native
`json` type for decoded JSON; reserve `any` for values whose shape is genuinely
unrestricted, such as plugin state or Go interop payloads.

```lammergeier
typeName: str = "invoice"
ids: list[int] = [10, 11, 12]
labels: dict[str, str] = {"new": "New", "paid": "Paid"}
seen: set[str] = {"a", "b", "c"}
payload: json = {"id": 10, "status": "new"}

func total(values: list[float]) -> float {
    acc: float = 0.0
    for v in values {
        acc += v
    }
    return acc
}
```

When a function accepts a callback, use a function type instead of
`any`:

```lammergeier
func applyTwice(f: func(int) -> int, x: int) -> int {
    return f(f(x))
}

func inc(x: int) -> int { return x + 1 }

func main() {
    print(applyTwice(inc, 5))       # 7
}
```

A call of a function-typed value is checked against its `func(...)` type
like a call of a named function: `f("a")` with `f: func(int) -> int` is a
type error (``argument `1` to `f` has type `str`, expected `int` ``), and so
are a missing or extra argument and a keyword argument (the parameters of a
function type have no names).

Lam has no `type(x)`: test a type with `isinstance(x, T)` or a `match` with
class patterns. `is` / `is not` compare identity (`err is first`, `x is
None`), so a class or interface name is no operand: `err is Oops` is an
error whose hint is `isinstance(err, Oops)`.

### Conversions: `int()`, `float()`, `bool()`

| Argument | Result |
|---|---|
| `int`, `float` and other numerics | converted (`int(3.7)` truncates to `3`; `bool(n)` is `n != 0`) |
| `bool` | `1` / `0` (`1.0` / `0.0`) |
| `str` | parsed, surrounding whitespace ignored; malformed text throws `ParseError`, a `ValueError` (`int("42")`, `int(" 7 ")`, `float("2.5")`, `bool("true")`) |
| `json` | JSON numbers and booleans convert, JSON strings are parsed (`ParseError`), arrays/objects/null throw `TypeError` |
| class instance | calls `__int__` / `__float__` / `__bool__` (inherited methods included); compile error when the class does not define it |
| `any` | compile-time **warning**; checked at runtime: `int` accepts every integer kind (`int64` database values, `uint16`, …), `float` every floating kind (`float32`, `float64`), `bool` a bool; anything else throws `TypeError` |
| anything else (`list`, `dict`, `bytes`, …) | compile error: ``cast `int` is not defined for `list[int]` `` |

Use `Conv.parse(s)` when malformed input is an expected outcome and you want a
`Result` instead of an exception. Conversion methods take only `self` and return
the target type:

```lammergeier
class Money {
    func init(self, cents: int) {
        self.cents: int = cents
    }

    func __int__(self) -> int { return self.cents }
    func __float__(self) -> float { return float(self.cents) / 100.0 }
    func __bool__(self) -> bool { return self.cents != 0 }
}

func main() {
    price: Money = Money(1250)
    print(int(price), float(price), bool(price))   # 1250 12.5 true
    print(int("42") + int(true))                   # 43
}
# Output:
# 1250 12.5 true
# 43
```

`str(x)` formats any value and never fails, including `any`; `str(data)` of a
`bytes` value is its UTF-8 text (see [Bytes](#bytes)).

### Data Flow With Collections

Lists, dicts, sets, tuples, destructuring, comprehensions, and slices
cover the common data-manipulation shapes:

```lammergeier
func main() {
    nums: list[int] = [1, 2, 3, 4, 5]
    evens: list[int] = [n for n in nums if n % 2 == 0]
    squares: dict[int, int] = {n: n * n for n in nums}

    first: int = nums[0]
    middle: list[int] = nums[1:4]
    nums[1:3] = [20, 30]

    user: dict[str, any] = {"id": 1, "email": "ada@example.com"}
    cfg: dict[str, dict[str, any]] = {
        "service": {
            "host": "localhost",
            "port": 8080
        }
    }
    { email } = user
    print(email)
}
```

Use `list[T]`, `dict[K, V]`, and `set[T]` annotations when the
literal is empty or when Go needs an exact element type. Nested
dictionary literals work in typed contexts and lower recursively; a
comma is required between entries, but the final entry in a dictionary
does not need a trailing comma.

```lammergeier
names: list[str] = []
counts: dict[str, int] = {}
flags: set[str] = {}
```

`==` and `!=` compare lists, dicts and sets by value, element by element
(like Python): `words == ["a", "b"]`, `counts == {"a": 1}`, `grid ==
[[1, 2], [3]]`. Elements of a class with `__eq__` compare through it;
other class instances compare by identity.

### Native JSON

`json` is a native recursive value type for REST payloads, configuration files,
database JSON/JSONB columns, and caches. It accepts JSON null (`None`), booleans,
strings, finite integer/float numbers, arrays, string-keyed objects, and nested
`json` values. Classes opt in with `func __json__(self) -> json` and are converted
explicitly with `json(instance)`. Numeric object keys, sets/tuples, arbitrary
`any`, and direct class values are rejected before Go emission.

```lammergeier
from lamjson import Json
from lamerrors import Result

class Image {
    func init(self, width: int, height: int) {
        self.width: int = width
        self.height: int = height
    }
    func __json__(self) -> json {
        return {"width": self.width, "height": self.height}
    }
}

payload: json = [{
    "hello": 100,
    "nested": {"y": [1, 2, 3]},
    "image": json(Image(1024, 1024))
}]

second: int = payload[0].nested.y[1]
payload[0].hello = 101
encoded: str = Json.encode(payload)?
```

Dot access is available only when the key is a Lam identifier (`value.name`,
`value.camelCase`, `value._private`). Every JSON string remains a valid key;
numeric strings, punctuation, empty strings, and whitespace use brackets:
`value["123"]`, `value["first-name"]`, `value[""]`, and `value[" "]`.
`value.123` is invalid Lam syntax because `123` is not an identifier.

Object bracket/property access and integer array indexing return `json`; an
annotated primitive assignment performs the runtime extraction
(`name: str = payload.name`); an integral number (`30`) is accepted where a
`float` is expected (`x: float = doc.sum`, a `float` parameter or return). `len` works on objects, arrays, and strings; `del
value["key"]` removes an object member. JSON values compare
structurally with `==` / `!=`, compare to `None` as JSON null, and support
`missing ?? fallback` in typed contexts.

Indexing a missing object key yields JSON null (`None`), and so does indexing
any JSON value that is not an object or an array (null, a string, a number or
a boolean, with a `str` or an `int` index): `doc.user.address.city ?? "unknown"`
is `"unknown"` when `user` is null or absent, and `doc["name"][0]` on a string
is `None` (convert with `name: str = doc.name` to work with its characters).
Integer indexing out of an array's bounds and a `str` index on an array (or an
`int` one on an object) still fail at run time.

The builtin `json(value)` performs statically checked conversion. A string stays
a JSON string; use `Json.decode(text)` to parse encoded JSON. A custom class must
implement `__json__` and still be passed explicitly to `json(instance)` (also
`json(self)` in a method). Like other methods, `__json__` dispatches on the
object: `json(p)` with `p: Problem` holding a subclass instance runs the
subclass's override (as do `html(p)`, `xml(p)`, markup slots, `str(p)` and
explicit `p.__json__()` calls for `__html__` / `__xml__` / `__str__`).
Like Python objects, json values are shared, not copied: a json value put
into a json literal (`{"user": user}`), returned by `__json__`, converted again
with `json(x)` or assigned to a member (`doc.user = user`) is the same value
in both places; `Json.copy(doc)` makes an independent copy. Lam collections
(`dict`, `list`) are converted, which copies them.
`Json.fromDict`, `Json.fromList`, and `Json.fromValue` validate dynamic Lam
values and convert them to `json`. `Json.toDict` / `Json.toList` convert an
object/array back for algorithms where ordinary collections are more useful.
`Json.decode` and `Json.encode` use unsuffixed typed `Result` contracts. Native
`json` automatically brings in its runtime support, so literals and annotations
do not require an explicit import.

The semantic checker reports statically knowable JSON mistakes during Lam
compilation: non-string object keys; tuple/set arrays; incompatible nested
values; direct `any`; missing or malformed `__json__` declarations; implicit
class conversion; invalid `json(value)` arguments; invalid boolean/class/etc.
indices (only `str` or `int` are allowed); slices (`value[1:]`: convert an array
with `Json.toList` first); method calls (a `json` value has no methods:
`j.append(x)` would call the member `append`; build a `list[json]` and
convert it with `json(items)`); incompatible assignments/returns/call
arguments; and malformed literal strings passed to `Json.decode`,
`Json.decodeInto`, or `Schema.validate`.
Dynamic `Json.fromValue(any)` data, decoded wire shapes, object-vs-array access,
missing keys, bounds, cycles/depth, and non-finite runtime floats remain runtime
checks because their values are not knowable from source.

### Native HTML and XML

`html` and `xml` are native markup values, written between `<>` and `</>`
with `${expr}` slots. Text inserted anywhere is escaped, markup values are
inserted as markup, `<script>`/`<style>` content stays JavaScript/CSS, and
classes opt in with `__html__` / `__xml__`. Escaping does not make a value a
safe URL, script or style: the checker warns about dynamic values in URL
attributes, `on*` handlers, `<script>` and `style`, and lamhtml's
`Html.safeUrl`, `Html.jsValue` and `Html.safeCss` silence it (stdlib.md). Values support `+`, `+=`, `==`
and DOM-style methods (`select`, `first`, `setAttr`, `append`...). See
[Markup: html and xml](#markup-html-and-xml).

```lammergeier
func row(name: str, qty: int) -> html {
    return <><tr class="${'empty' if qty == 0 else ''}"><td>${name}</td><td>${qty}</td></tr></>
}

rows: list[html] = [row("Bag", 2), row("<Shoes>", 0)]
table: html = <><table>${rows}</table></>
feed: xml = <><?xml version="1.0"?><items count="${len(rows)}"/></>
```

### Control Flow

`if`, `elif`, `else`, `while`, `for`, `break`, `continue`, `defer`,
`try/catch/finally`, `do/catch`, and `match/case` are statement forms.
Boolean negation is `not`; `!` belongs inside `go!` blocks.

```lammergeier
func classify(n: int) -> str {
    if n < 0 {
        return "negative"
    } elif n == 0 {
        return "zero"
    }
    return "positive"
}

func findFirstEven(nums: list[int]) -> int {
    for n in nums {
        if n % 2 != 0 {
            continue
        }
        return n
    } else {
        return -1
    }
}

func describe(value: any) -> str {
    match value {
        case 0 { return "zero" }
        case [x, y] { return f"pair {x}/{y}" }
        case {"kind": k, **rest} { return f"kind={k}" }
        case _ { return "other" }
    }
}
```

### Functions, Defaults, Lambdas, and Nested Helpers

Functions support default arguments, variadic parameters, multiple
returns, nested helper functions, lambdas, and generic type
parameters.

```lammergeier
func greet(name: str, suffix: str = "!", times: int = 1) {
    for i in range(times) {
        print(f"hello, {name}{suffix}")
    }
}

func sumAll(*nums: int) -> int {
    total: int = 0
    for n in nums { total += n }
    return total
}

func divmod_(a: int, b: int) -> (int, int) {
    return a // b, a % b
}

func outer(base: int) -> func(int) -> int {
    func addBase(x: int) -> int {
        return base + x
    }
    return addBase
}

func identity[T](x: T) -> T {
    return x
}

func chooseFirst[T](a: T, b: T) -> T {
    func pick[U](x: U, _fallback: U) -> U {
        return x
    }
    return pick[T](a, b)
}
```

Nested helper functions may also be generic. They use the same
`func name[T, U: constraint](...)` syntax as top-level functions, can
capture typed locals from the enclosing function, and can be called with
inferred type arguments (`pick(a, b)`) or explicit type arguments
(`pick[int](a, b)`).

### Classes and Interfaces

Classes compile to Go structs with pointer receivers. **Prefer `init` for
constructors.** It is an alias of `__init__`, and both spellings are accepted.
Annotate fields where they are first assigned, and keep public method
signatures explicit.

```lammergeier
interface Stringable {
    func toString() -> str;
}

class Money {
    func init(self, cents: int, currency: str = "EUR") {
        self.cents: int = cents
        self.currency: str = currency
    }

    func add(self, other: Money) -> Money {
        if self.currency != other.currency {
            throw ValueError("currency mismatch")
        }
        return Money(self.cents + other.cents, self.currency)
    }

    func toString(self) -> str {
        return f"{self.currency} {self.cents}"
    }
}
```

Use operator overloads only when the operator is the clearest API.
Named methods are better for domain operations with side effects or
surprising constraints.

```lammergeier
class Vec2 {
    func init(self, x: float, y: float) {
        self.x: float = x
        self.y: float = y
    }

    func __add__(self, other: Vec2) -> Vec2 {
        return Vec2(self.x + other.x, self.y + other.y)
    }

    func __eq__(self, other: Vec2) -> bool {
        return self.x == other.x and self.y == other.y
    }
}
```

### Error Handling Strategy

Use exceptions (`throw`, `try/catch/finally`) for programmer bugs,
invariants, and failures that should unwind the stack. Use
`Result` for expected failures callers should handle locally.

```lammergeier
from lamerrors import Result, Error

func readConfig(path: str) -> Result {
    if path == "" {
        return Result.Err(Error("ConfigError", "path is empty"))
    }
    return Result.Ok(path)
}

func boot(path: str) -> Result {
    cfg: str = readConfig(path)?
    return Result.Ok(f"loaded {cfg}")
}

func main() {
    do {
        msg: str = boot("settings.toml")?
        print(msg)
    } catch err {
        print(f"boot failed: {err}")
    }
}
```

### When to Use `go!`

Prefer Lam syntax for application logic. Use `go!` when you need:

- a Go import or package not wrapped by the stdlib;
- a two-value (`, ok`) type assertion on a Go interface value (Lam
  converts `any` to a concrete type on its own, see
  [From `any` to a concrete type](#from-any-to-a-concrete-type));
- a goroutine, select statement, mutex, or channel pattern not covered
  by `lamconcurrency`;
- exact access to generated Go names via `LAMMERGEIER.*`;
- a small low-level performance escape hatch.

```lammergeier
go! {
    import "strings"
}

func shout(v: any) -> str {
    out: str = ""
    _ = v  # referenced inside go!
    go! {
        if s, ok := v.(string); ok {
            out = strings.ToUpper(s)
        }
    }
    return out
}
```

Keep `go!` blocks small and typed at the boundary: convert dynamic
values into Lam locals before returning to normal Lam code.

---

## Table of Contents

1. [Basic Types](#basic-types)
2. [Variables & Annotations](#variables--annotations)
3. [Constants](#constants)
4. [Function Types](#function-types)
5. [Functions](#functions)
6. [Ternary Operators](#ternary-operators)
7. [Variadic Arguments](#variadic-arguments)
8. [Classes](#classes)
9. [Constructors](#constructors)
10. [Inheritance](#inheritance)
11. [Operator Overloading](#operator-overloading)
12. [Static Members](#static-members)
13. [Interfaces](#interfaces)
14. [Private Members](#private-members)
15. [Async / Await](#async--await)
16. [Control Flow](#control-flow)
17. [For-Else / While-Else](#for-else--while-else)
18. [Match / Case](#match--case)
19. [List Comprehensions](#list-comprehensions)
20. [Multidimensional Comprehensions](#multidimensional-comprehensions)
21. [Dictionary Comprehensions](#dictionary-comprehensions)
22. [Dictionaries with Non-String Keys](#dictionaries-with-non-string-keys)
23. [Enumerate](#enumerate)
24. [F-Strings](#f-strings)
25. [Markup: html and xml](#markup-html-and-xml)
26. [Multi-line Expressions](#multi-line-expressions)
27. [Multiline Strings](#multiline-strings)
28. [Comments](#comments)
29. [File Management](#file-management)
30. [Try / Catch / Finally](#try--catch--finally)
31. [Errors & Results](#errors--results)
32. [With Statement](#with-statement)
33. [Del Statement](#del-statement)
34. [Slice Assignment](#slice-assignment)
35. [Generators / Yield](#generators--yield)
36. [Functional Programming](#functional-programming)
37. [Multiple Return Values](#multiple-return-values)
38. [Importing Custom Libraries](#importing-custom-libraries)
39. [Standard Library](#standard-library)
40. [Raw Go Injection (go!)](#raw-go-injection-go)
41. [Default Parameter Values](#default-parameter-values)
42. [Function Overloading](#function-overloading)
43. [Compilation](#compilation)

---

## Basic Types

| Type         | Go Type        |
|--------------|----------------|
| `int`        | `int`          |
| `float`      | `float64`      |
| `str`        | `string`       |
| `bool`       | `bool`         |
| `bytes`      | `[]byte`       |
| `list[T]`    | `[]T`          |
| `dict[K, V]` | `map[K]V`      |
| `json`       | `LamJSON`      |
| `html`       | `LamHTML`      |
| `xml`        | `LamXML`       |
| `any`        | `interface{}`  |
| `None`       | (empty return) |

### Arithmetic and division

`+`, `-`, `*` keep ints as ints; any `float` operand makes the result a
`float`. An `int` value is accepted wherever a `float` is expected and
widens implicitly, as in Python: a `float` parameter (`half(n)`), the result
of a `-> float` function (`return n + 1`), elements of a `list[float]` /
`dict[str, float]`, a `float` variable or field (`f = n * 2`, `total += n`),
a comparison with a float (`n < x`). Division follows Python:

| Expression | Result | Notes |
|------------|--------|-------|
| `7 / 2`    | `3.5`  | `/` is always a float division |
| `4 / 2`    | `2.0`  | a `float` even when exact |
| `7 // 2`   | `3`    | floor division: an `int` for two ints |
| `-7 // 2`  | `-4`   | floors toward negative infinity |
| `-7 % 2`   | `1`    | `%` takes the sign of the divisor |
| `7 % -2`   | `-1`   | |
| `-7.5 // 2` | `-4.0` | a `float` operand gives a `float` |
| `-7.5 % 2` | `0.5`  | floats too |
| `2 ** 10`  | `1024` | `**` of two ints is an exact `int` |
| `2 ** 0.5` | `1.4142135623730951` | a `float` operand gives a `float` |
| `2.0 ** -1` | `0.5` | negative exponents need a `float` base |

`a == (a // b) * b + a % b` always holds. `int ** int` wraps on overflow
like every int operation, and a negative exponent raises `ValueError` (an
`int` cannot hold `2 ** -1`); constant powers that overflow 64 bits or have
a negative exponent are compile-time errors. A zero divisor raises
`ZeroDivisionError` for every form (`/`, `//`, `%`, ints and floats; never
an infinity), and a constant `0` divisor is a compile-time error.

```lammergeier fragment
n: int = 7
half: float = n / 2      # 3.5
middle: int = n // 2     # 3
xs[len(xs) // 2]         # an index must be an int: use //
mean: float = total / len(values)
```

Assigning an `int / int` where an `int` is expected is a type error with a
hint (``cannot assign `float` to `int` variable `middle` (`/` always gives
a `float`; use `//` for integer division)``), and `/=` on an `int`
variable is one too (use `//=`).

### Evaluation order

The calls of an expression (function and method calls, and the operators
the generated Go computes in a call, such as `/`, `//` and `%` with their
zero check, or a ternary) run once each, left to right in source order. The
other operands (variable and field reads, list indexes) follow Go's rule:
their order relative to the calls of the same expression is unspecified,
and in practice they are read after the calls. When a call changes a variable the expression
also reads (`n + bump()` where `bump` changes `n`), or when an operand can
raise (`xs[i] > check()` with `i` out of range, while `check` prints or
raises), the result depends on that order: read the value (or index the
list) in its own statement first. `and`, `or` and the ternary still
short-circuit: the right side runs only when it is needed.

```lammergeier
count: int = 0

func next() -> int {
    count += 1
    return count
}

func main() {
    before: int = count       # read before the call, in its own statement
    print(before + next())
}
# Output:
# 1
```

### Widening to `any`

Any value can be stored where `any` is expected (`a: any = 3`). A list or a
dict of a concrete type is accepted where a `list[any]` / `dict[K, any]` is
expected, as in Python: annotated assignments and reassignments, arguments,
returns, `Result.Ok(...)` payloads, `?` results (`xs: list[any] = rows()?`),
fields, `any` targets, `extend` / `+=`, and nested lists
(`list[list[int]]` to `list[list[any]]` or `list[any]`); likewise
`list[int]` where a `list[float]` is expected. In Go a `[]int` is not a
`[]interface{}`, so the widened value is a **copy**: element writes and
appends through it do not reach the original list (and a `list[any]`
parameter receiving a `list[int]` works on its own copy). The keys must
still match (`dict[int, int]` is not a `dict[str, any]`), lists of a class
stay invariant (`list[Square]` is not a `list[Shape]`) and sets do not
widen.

```lammergeier
ys: list[int] = [1, 2, 3]
xs: list[any] = ys          # a copy of ys
xs[0] = "one"
xs.append(4.5)
print(xs, ys)               # [one 2 3 4.5] [1 2 3]
counts: dict[str, int] = {"a": 1}
meta: dict[str, any] = counts
```

### From `any` to a concrete type

The other direction is a run-time check. An `any` value is accepted where a
concrete type is expected — an annotated variable, a re-assignment of a
typed variable or field, a `return` from a function with a declared result,
an argument for a typed parameter, an item of a typed list / dict / set —
whatever produces it: an element of a `list[any]` or `dict[K, any]`, an
`any` local, parameter or field (`Result.value` too), `unwrap()` of an
untyped `Result`, the result of a function, method, static method or lambda
declared `-> any` (also imported), a generic result bound to `any`, and `?`
on a `Result[any]`. The value is checked when it is converted, the same way
for every source: an `int` is accepted (and widened) where a `float` is
expected, a subclass instance where its base class is expected (it becomes
the base-class view), `None` where a class is expected, and a `list[any]` /
`dict[str, any]` holding values of the item type where a typed list / dict
is expected; anything else throws a `TypeError` (catchable like any
exception):

```lammergeier fragment
func lookup(key: str) -> any { ... }

row: dict[str, any] = {"name": "Ann", "age": 41}
name: str = row["name"]
age: float = lookup("age")        # 41 -> 41.0
take(lookup("count"))             # func take(n: int)
try {
    bad: int = lookup("name")
} catch TypeError as e {
    print(e)
}
```

Use `isinstance` / `match` (`case int(n)`) when the dynamic type decides what
to do, and `int(x)` / `float(x)` / `str(x)` to convert between kinds (a
`str` holding `"41"` is not an `int`). An operation that needs a concrete
type (a member, an operator, indexing, iteration, ...) is a compile error on
an `any` value: give it a type first with an inline cast
(`(lookup("user") as User).name`, below), an annotation
(`u: User = lookup("user")`) or a narrowing.

### Casts: `as`

`expr as T` converts `expr` to `T` with exactly the run-time check of an
annotated assignment `value: T = expr` (the same conversion, the same
`TypeError` on a mismatch) and its static type is `T`, so it can be used
in place, without a temporary variable:

```lammergeier fragment
func lookup(key: str) -> any { ... }

row: dict[str, any] = {"count": 41, "name": "ada", "items": ["a", "b"]}
next: int = row["count"] as int + 1           # (row["count"] as int) + 1
print((row["name"] as str).toUpper())         # ADA
print((lookup("user") as User).name)
for item in row["items"] as list[str] {       # a typed list, item by item
    print(item.toUpper())
}
take(row["count"] as float)                   # 41 -> 41.0
```

From an `any` value every conversion of
[From `any` to a concrete type](#from-any-to-a-concrete-type) applies: an
`int` is accepted (and widened) as a `float`, a subclass instance as its
base class, `None` as a reference (a class, an interface, `html`, `json`...; as a value type it throws `TypeError: None is not a str`), a `list[any]` /
`dict[str, any]` holding values of the item type as a typed list / dict;
anything else throws a catchable `TypeError`. From a value whose type is
already concrete the cast is checked statically:

| Cast | Result |
|---|---|
| same type (`n as int` with `n: int`) | the value itself |
| widening (`n as float`, `xs as list[any]`), upcast (`square as Shape`), `x as any` | the conversion an annotated assignment does |
| downcast: a base class or an interface as a subclass / implementing class (`shape as Square`, `priced as Order`) | checked at run time, like an `isinstance` narrowing: another class throws `TypeError`, `None` stays `None` (an annotated assignment never downcasts implicitly) |
| `json` as `int` / `float` / `str` / `bool` | the run-time extraction of an annotated `json` assignment (`doc.name as str`) |
| impossible (`"a" as int`, `2.5 as int`, `xs as str`, unrelated classes) | compile error: ``cannot cast `str` to `int` with `as`: `as` checks the type, it does not convert between kinds; use `int(...)` to parse or convert`` |

`as` checks and views a value; it never parses or converts between kinds:
use `int(x)`, `float(x)`, `str(x)`, `bool(x)` for that.

**Precedence.** `as` binds tighter than every binary operator (arithmetic,
bitwise, comparisons, `??`, `and` / `or`) and looser than unary operators,
`**`, calls, indexing and member access (like Kotlin's `as`):

| Source | Means |
|---|---|
| `row["n"] as int + 1` | `(row["n"] as int) + 1` |
| `a + b as int` | `a + (b as int)` |
| `2 * v as int` | `2 * (v as int)` |
| `-x as float` | `(-x) as float` |
| `v as int < 3`, `not v as bool` | `(v as int) < 3`, `not (v as bool)` |
| `v as any as int` | `(v as any) as int` |
| `(v as User).name`, `(v as list[int])[0]` | a member or an index of the cast value needs parentheses |

The target is one type, possibly generic (`list[str]`, `dict[str, int]`,
`Box[User]`) or dotted (`pkg.User`); a union needs parentheses
(`v as (int | str)`), since a bare `|` after the type is the bitwise
operator. The other uses of `as` keep their meaning: `import x as y`,
`from m import a as b`, `catch E as e`, `with open(p) as f` and
`case pattern as name` bind names (in `catch` and `with` the value before
`as` is a name, a dotted name, a call or a parenthesised expression).

**Operations on `any`.** These need a concrete type and are compile errors
(kind `any`) on a value whose type is `any` — an element of a `list[any]` /
`dict[K, any]`, an `any` local, parameter or field, the result of a
`-> any` callable, `?` on a `Result[any]`, a generic result bound to `any`:
member access and method calls (`row["name"].toUpper()`), arithmetic,
bitwise and unary operators, `<` / `<=` / `>` / `>=`, indexing and slicing,
an `any` index into a typed list or dict, iteration (`for`, comprehensions),
unpacking, item and member writes, calls (`f(1)` with `f: any`), the
right operand of `in`, conditions (`if` / `while` / ternary, `not`, `and` /
`or`) and the builtins `len`, `reversed`, `sorted`, `enumerate`, `zip`,
`list`, `set`, `dict`, `tuple`, `range`, `abs`, `min`, `max`. The message
names the expression and the fixes:

```text
line 3: error[any]: `row["count"]` has type `any`, so operator `+` needs a concrete type;
cast it inline (`row["count"] as int`), annotate a variable (`value: int = row["count"]`),
convert between kinds (`int(x)`, `float(x)`, `str(x)`) or narrow it with `isinstance` / `match`
```

Well-defined operations stay allowed on `any`: `==` / `!=`, `is None` /
`is not None`, `x ?? fallback`, `str(x)`, `repr(x)`, `print(x)`,
f-string slots, `isinstance`, `match`, `x in xs` (an `any` needle),
assignment to an `any` or a typed target, passing it as an `any` or a
typed argument (both convert as above), `int(x)` / `float(x)` / `bool(x)`
(checked at run time, with a warning), `Json.fromValue(x)`, and the cast.
`json` values are not `any`: their documented accessors and conversions are
unchanged; `r.error` of a `Result` keeps the members of lamerrors' `Error`.

### Bytes

`bytes` is a sequence of byte values (Go `[]byte`): file contents, hashes,
network frames.

```lammergeier
data: bytes = bytes("héllo")        # the UTF-8 encoding (6 bytes)
text: str = str(data)               # decoded back: "héllo"
codes: bytes = bytes([104, 105])    # from a list[int]
dup: bytes = bytes(data)            # a copy
none: bytes = bytes()               # empty (so is `[]`)

shifted: bytes = [b + 1 for b in codes]     # comprehensions build bytes
header: bytes = [len(data), 0]              # int expressions too

first: byte = data[0]               # 104 (a `str` index is a one-character `str`)
code: int = int(data[-1])
part: bytes = data[1:3]             # Python slicing (clamped, negative, steps)
joined: bytes = data + bytes("!")   # a new value; `+=` too
same: bool = data == bytes("héllo") # compares the contents
found: bool = 104 in data and bytes("ll") in data   # a byte value or a sub-sequence
print(data, f"[{data}]")            # héllo [héllo]: the text, like str(data)
```

- `bytes(x)` takes a `str` (UTF-8), a `bytes` (copied) or a `list[int]`; an
  `any` holding one of these is converted at run time. Other types are a
  compile error.
- Items written where `bytes` is expected — list literals, comprehensions, a
  `list[int]` given to `bytes(...)` — must be 0..255: a constant outside the
  range is a compile error and a computed one throws `ValueError: byte must be
  in range(0, 256), got 300` (no silent wrap-around). An existing
  `list[int]` variable is not a `bytes`: convert it with `bytes(codes)`.
- Indexing and iteration give `byte` values (`for b in data`, also in
  comprehensions), which compare with ints (`data[0] == 104`, `b >= 97`)
  and convert with `int(b)`. In arithmetic with a number or another byte a byte is an
  `int` (`total += b`, `b * 2`, `b // 16`; `b / 2` is a `float`), so the
  result never wraps around at 255; storing an int back into a `byte`
  (`first += 1`, `data[i] += n`) is range-checked like a list item.
- `x in data` takes an int byte value (one outside 0..255 is never present)
  or `bytes`; a `str` needle is a compile error (use `bytes(needle)`).
- `str(data)`, `print(data)` and f-strings decode UTF-8 (invalid sequences
  are kept as they are); `repr(data)` keeps Go's `[]byte{...}` form.

---

## Variables & Annotations

Variables are declared with type annotations:

```lammergeier
x: int = 10
name: str = "hello"
pi: float = 3.14
active: bool = true
items: list[int] = [1, 2, 3]
scores: dict[str, int] = {"alice": 100, "bob": 95}
```

---

## Constants

`const NAME [: TYPE] = EXPR` declares an immutable binding. The type
annotation is optional — the compiler infers it from the literal or
expression on the right. The semantic checker rejects any later
assignment, augmented assignment, or `const`-redeclaration of the same
name. Constants can be top-level or function-local:

```lammergeier
const PI: float = 3.14
const COUNT = 10        # type inferred as int

func main() {
    const greeting = "hello"
    const limit: int = COUNT * 2
    print(PI, greeting, limit)
}
```

A constant protects only the name, not the value: mutating an
attribute or element of a const-bound object is allowed, just as Go
allows mutation through a `var` of pointer/slice type:

```lammergeier
const arr: list[int] = [1, 2, 3]
arr[0] = 99             # OK — `arr` itself isn't reassigned
# arr = [4, 5, 6]       # error: cannot reassign constant `arr`
```

### Discarding a value with `_`

`_` is the **blank target**, identical to Go's `_`. Use it to call a
function purely for its side effects when the return value isn't
needed, or to suppress an unused-variable diagnostic:

```lammergeier
func touch() -> int { return 1 }

func main() {
    _ = touch()         # call ignored — return value discarded
}
```

The transpiler lowers `_ = expr` to a plain Go `_ = expr` (Go's
blank identifier is pre-declared, so `:=` would be an error here —
the compiler picks the right form automatically). Multiple `_`
targets in tuple-unpacking work the same way: `_, ok := mp[k]`.

---

## Function Types

A function signature can itself be used as a type. Variables, parameters,
return values, and collection elements may be typed as
`func(T1, T2, ...) -> R`. Omit the `-> R` clause for void functions
(`func()`):

```lammergeier
func add(a: int, b: int) -> int { return a + b }
func mul(a: int, b: int) -> int { return a * b }
func greet() { print("hello") }

func apply(op: func(int, int) -> int, x: int, y: int) -> int {
    return op(x, y)
}

func main() {
    f: func(int, int) -> int = add        # function-typed variable
    print(f(2, 3))                         # 5

    ops: list[func(int, int) -> int] = [add, mul]
    print(apply(ops[1], 4, 5))             # 20

    cb: func() = greet                     # void function type
    cb()                                   # hello
}
# Output:
# 5
# 20
# hello
```

The compiler lowers `func(T, U) -> V` to Go's `func(T, U) V`, so
function-typed values are first-class Go values you can store, pass,
and return. An inline list / dict / set literal passed to a function value
takes its declared parameter type (`size(["a"])` with
`size: func(list[str]) -> int` passes a `list[str]`), and a subclass
instance is accepted where the function value expects its base class
(`rate(book)` with `rate: func(Item) -> float` and `book: Featured`,
`class Featured(Item)`), for function-typed locals, parameters, fields and
collection elements (`fns[0]("a", [Item(1)])`) alike, exactly as for a
declared function; the callee still sees the `Featured` object, so its
overrides run. A call through a function value has its declared result type,
whatever holds the value (a parameter, local, field, also of an imported
class, a collection element, a returned function): with `fn: func(int) ->
Result[list[int]]`, `fn(1).unwrap()`, `fn(1)?` and `fn(1).unwrapOr([])` are
a `list[int]` (`len(...)`, `[0]`, `for x in ...`), and
`loader(3).unwrap().name` reads a field of the payload class. `None` is a
valid function value (the unset callback, as a Go `nil` func):
`self.onDone: func(int) = None`, tested with `if self.onDone != None {
self.onDone(code) }`.

A module function passed by name to a parameter of function type may have
more parameters when the extra ones have defaults, and may return a value
where the callback returns nothing: `apply(suffix, "a")` with `f: func(str)
-> str` and `func suffix(text: str, mark: str = "!")` passes a closure that
calls `suffix(text, "!")` (Go function values must match exactly, so the
compiler writes that closure). A parameter typed by a union of callback
types (`handler: func(R) | (func(R) -> str)`) receives the function value as
is, so there the function must have exactly the callback's parameters; a
lambda fills the defaults: `register(lambda a: suffix(a))`. An overloaded
function is not a value (pass a lambda calling it).

---

## Functions

Functions use the `func` keyword with type annotations and return type. Blocks use `{}`:

```lammergeier
func add(a: int, b: int) -> int {
    return a + b
}

func greet(name: str) -> str {
    return f"Hello, {name}!"
}

func main() {
    print(add(3, 4))        # 7
    print(greet("World"))   # Hello, World!
}
```

### List parameters

A `list` argument is passed as a Go slice: writes to its elements
(`xs[0] = 1`, `xs.sort(inplace=true)`) are seen by the caller, but changes of
its length (`append`, `extend`, `insert`, `pop`, `xs += ys`) are not — unlike
Python, where the caller's list grows too. The compiler warns
(`warning[list-param]`) when a function changes the length of a list
parameter it does not return. Return the list and reassign it at the call
site, or keep the list in a class field:

```lammergeier
func withItem(items: list[int], v: int) -> list[int] {
    items.append(v)
    return items
}

func main() {
    xs: list[int] = [1]
    xs = withItem(xs, 2)
    print(xs)               # [1 2]
}
```

A function that rebinds the parameter first (`xs = xs[:]`) works on its own
list and is not warned about.

---

## Ternary Operators

Inline conditional expressions:

```lammergeier fragment
label: str = "big" if x > 5 else "small"

# In return statements
func classify(age: int) -> str {
    return "adult" if age >= 18 else "minor"
}

# In function arguments
print("even" if x % 2 == 0 else "odd")
```

A dict literal right after `else`, or as the first element of a set, reads
as the start of a block: parenthesise it (`x if c else ({"a": 1}[k])`,
`{({"a": 1}[k]) for k in keys}`). Without the parentheses it is a syntax
error.

Both branches must have compatible types. A `None` branch next to a
reference (a class, an interface, `html`...) has the reference's type
(`u if ok else None` is a `User`). Next to a value type, which cannot be
`None` ([What can be `None`](#what-can-be-none)), it makes an `any`
(`"x" if c else None`): valid in a new unannotated variable, an `any`
variable, field, parameter or result, a list item, a JSON value, an
f-string slot and a markup attribute (where `None` omits the attribute),
and a compile error where a `str` is expected (``cannot assign `None` to
`str` variable `s` (a `str` cannot be `None`: ...)``):

```lammergeier fragment
wrap = cls if cls != "" else None        # an any: the class, or None
link: html = <><a href="${url}" target="${'_blank' if external else None}" class=${wrap}>go</a></>
```

---

## Variadic Arguments

Accept a variable number of arguments with `*`:

```lammergeier
func sum_all(*nums: int) -> int {
    total: int = 0
    for n in nums {
        total += n
    }
    return total
}

func main() {
    print(sum_all(1, 2, 3, 4))  # 10
}
```

---

## Classes

Classes with typed fields and methods:

```lammergeier
from lammath import Math

class Point {
    func init(self, x: int, y: int) {
        self.x: int = x
        self.y: int = y
    }

    func distance(self) -> float {
        return Math.sqrt(float(self.x * self.x + self.y * self.y))
    }
}

func main() {
    p: Point = Point(3, 4)
    print(p.distance())  # 5
}
```

Only a leading `self` is the receiver of a method (a `static func` has
none); `cls` is an ordinary parameter name (`func name(self, cls: str)`).

A field is declared by its first annotated assignment `self.x: T = value`
in `init`, also inside a block of `init` (an `if` / `else` branch, a loop, a
`match` arm). Declare it once per path with one type (annotations of one
field naming different types are an error); on a path that never assigns
it the field keeps its zero value (`0`, `""`, `false`, an empty
collection, `None` for a class type):

```lammergeier
class Box {
    func init(self, big: bool) {
        if big {
            self.size: int = 10
            self.label: str = "big"
        } else {
            self.size = 1        # the same field
        }
    }
}

print(Box(false).size, Box(false).label == "")   # 1 true
```

A bare `return` ends `init` early (also from a loop or a `try` / `catch`);
the constructor still returns the object.

Fields can also be declared in the class body. An initializer there is a
per-instance default: every constructor assigns it before running the
`init` body (ancestors' defaults first), and each instance gets its own
fresh value, so `items: list[T] = []` is not shared between instances.
A subclass with its own `init` gets the defaults of every ancestor too,
whether or not it calls `base.init()` and also when the ancestors are
declared in another module (their initializers are evaluated in that
module):

```lammergeier
class Counter {
    name: str = "anon"
    count: int = 0

    func init(self, n: int) {
        self.count = n       # overrides the default
    }
}

print(Counter(3).name)       # anon
```

A field and a method of a class cannot share a name (Go gives a struct's
fields and methods one namespace): `self.entries` assigned in `init` (or a
class-body `entries` field) next to `func entries(self)` is an error at the
later of the two declarations, ``duplicate class member `entries`: class
`Catalog` has a field `entries` (line 3) and a method `entries` (line 6)``;
rename one of them (`_entries` and `entries()` is the usual getter shape). A
static method is a package-level function and may share its name with an
instance field. The same holds across inheritance (a subclass method named
like an inherited field, or the reverse, see [Inheritance](#inheritance)),
and an interface method is not satisfied by a field: ``class `Catalog` does
not satisfy interface `Listing`: missing method `entries` (`Catalog.entries`
is a field, not a method ...)``.

Only `__str__` / `__repr__` define how an object prints. An ordinary method
`error(self) -> str` or `string(self) -> str` (Go `Error()` / `String()`)
does not turn the class into a Go `error` or `fmt.Stringer`: `print(obj)`,
f-strings and the message of a thrown object still use `__str__` or the
fields.

---

## Constructors

**`init` is the preferred constructor spelling.** It is an alias of
`__init__`, and the compiler accepts both spellings with identical behavior.
New code, standard-library APIs, and examples should use `init`:

```lammergeier
class Circle {
    func init(self, r: int) {
        self.r: int = r
    }

    func area(self) -> float {
        return 3.14159 * float(self.r * self.r)
    }
}

func main() {
    c: Circle = Circle(5)
    print(c.area())
}
```

The legacy spelling remains valid for compatibility:

```lammergeier
class LegacyCircle {
    func __init__(self, r: int) {
        self.r: int = r
    }
}
```

---

## Inheritance

Classes can inherit from one or more parent classes. With one unnamed parent,
the compiler provides a `base` alias inside the child body:

```lammergeier
class Animal {
    func init(self, name: str, species: str) {
        self.name: str = name
        self.species: str = species
    }

    func speak(self) -> str {
        return f"{self.name} the {self.species}"
    }
}

class Dog(Animal) {
    func init(self, name: str, breed: str) {
        base.init(name, "dog")
        self.breed: str = breed
    }

    func speak(self) -> str {
        return f"{base.speak()} barks"
    }
}
```

`init` and `__init__` are equivalent constructor spellings. Calling
`base.init(...)` or `base.__init__(...)` initializes the embedded parent part
of the current child instance.

A parameter named `base` (or like a named parent alias) is allowed: it
shadows the alias in that method. A failing member access on it that the
parent has (`base.init(...)` with `base: int`) says so: `` `int` has no
method `init`; `base` here is the parameter `base: int`, which hides the
parent-class alias: rename the parameter to reach the parent``.

Methods are virtual: when a parent method calls `self.method()`, the override
of the object's actual class runs, as in Python or Java. Explicit parent calls
such as `base.speak()` always run the parent implementation:

```lammergeier
class Shape {
    func area(self) -> int { return 0 }
    func describe(self) -> str { return f"area {self.area()}" }
}

class Square(Shape) {
    func area(self) -> int { return 9 }
}

print(Square().describe())   # area 9
```

An override takes the parent method's parameter types. Its return type is
the parent's or, when the parent returns a class, a subclass of that class
(a *covariant* return): a builder can return its own class, so chains on the
subclass keep its methods while calls through the parent type still get a
parent and still run the override:

```lammergeier fragment
class Problem {
    func withError(self, field: str, message: str) -> Problem { ...; return self }
    static func validation(where: str) -> Problem { ... }
}

class AppProblem(Problem) {
    func withError(self, field: str, message: str) -> AppProblem { ...; return self }
    func withCode(self, code: str) -> AppProblem { ...; return self }
    static func validation(code: str) -> AppProblem { ... }   # not an override
}

p: AppProblem = AppProblem.validation("E1").withError("a", "b").withCode("E2")
q: Problem = p
q.withError("c", "d")        # AppProblem.withError, returns a Problem
```

Covariant returns are not available for methods of generic classes, for
returns of a generic class and for `async` methods (a compile error says
so). Static methods do not override: `AppProblem.validation` and
`Problem.validation` are two functions, each called through its class, so a
subclass may declare a static method of a base static's name with any
signature (a static method may not replace an instance method, nor the
reverse). A subclass method may not take the name of an inherited field, nor a
subclass field the name of an inherited method (``class `Catalog` method
`entries` conflicts with inherited field `Base.entries` — rename the method or
the field``, reported at the subclass's declaration). A subclass embeds each
direct base as a Go field named after it, so its instance methods and fields
may not be spelt like a base class either (`func shape(self)` in
`class Square(Shape)`: ``method `shape` has the Go name of its base class
`Shape` ``); private and static methods are fine.

When a method or field is not declared on the child, ordinary access through
`self` or an instance can use the inherited member:

```lammergeier fragment
dog: Dog = Dog("Rex", "labrador")
print(dog.name)
print(dog.speak())
```

### Subtyping

A subclass instance is usable wherever its base class is expected: function
and method parameters, variables and re-assignments, returns, fields,
elements of `list[Base]` / `dict[str, Base]` (literals,
`append`, `insert`, `extend([...])`, `d[k] = v`), `??`, ternaries and `==` /
`!=` comparisons (with `None` or another value). Calls on a base-typed value
run the override of the object's actual class, field access reads the
shared base fields, and `isinstance` tests the actual class:

```lammergeier fragment
class Circle(Shape) {
    func init(self, r: int) { self.r: int = r }
    func area(self) -> int { return 3 * self.r * self.r }
}

func total(shapes: list[Shape]) -> int {
    n: int = 0
    for s in shapes {
        n += s.area()              # Square.area / Circle.area / Shape.area
    }
    return n
}

shapes: list[Shape] = [Square(), Circle(2), Shape()]
print(total(shapes))               # 21
s: Shape = shapes[0]
print(isinstance(s, Square))       # true
```

This also holds across modules: a library function taking a `Shape`
dispatches to the overrides of subclasses declared by the program that
imports it.

The other direction is explicit. `sq: Square = shape` is a compile error;
narrow a base-typed value with a class pattern, which binds the subclass
view (`as`) and its fields:

```lammergeier fragment
func describe(s: Shape) -> str {
    match s {
        case Square() as sq { return f"square {sq.area()}" }
        case Circle(r=r) { return f"circle of radius {r}" }
        case _ { return "some shape" }
    }
}
```

or test it with `isinstance`, which narrows the variable where the test
holds (`if isinstance(s, Square) { print(s.side) }`, see "isinstance" →
"Narrowing").

Collections are invariant: an existing `list[Square]` cannot be assigned to
a `list[Shape]` (the alias could then receive a `Circle`); build the
`list[Shape]` from the elements instead.

Without an annotation, a list or set literal (or the values of a dict
literal) mixing instances of several classes has their least common base
class as its item type, and a ternary choosing between them has that class
as its type: `for s in [Square(), Circle(2), Shape()]` gives `s` the type
`Shape` (calls run the overrides), `shapes = [Square(), Shape()]` is a
`list[Shape]`, `{"a": Square(), "b": Circle(1)}` a `dict[str, Shape]` and
`Square() if big else Shape()` a `Shape`. Classes that share no base class
(nor a single most derived one) leave the item type `any`: using a member
of such an item (`for x in [User(), Order()] { x.save() }`) is a compile
error until it is narrowed with `isinstance` / `match`, or the collection is
annotated with a common base class or interface (`items: list[Saveable] =
[User(), Order()]`). Interfaces are never inferred: conformance is
structural, so a class satisfies many of them.

Likewise, an item of type `any`, or one whose type the compiler cannot
determine (the result of an untyped lambda), makes the items of an
unannotated literal `any`: `[anyv(1), 2]` is a `list[any]` (it may receive
`append("x")`), not a `list[int]` decided by the other items. Annotate the
variable to choose another type.

### Inherited constructors

A class without its own `init` inherits the `init` of its nearest ancestor
that has one, like Python: the same parameters, defaults and named
arguments. With several levels the nearest one wins; with several bases the
first base (depth-first, left to right) whose chain declares an `init`. The
subclass's class-body field defaults still apply:

```lammergeier
class Animal {
    legs: int = 4
    func init(self, name: str, age: int = 1) {
        self.name: str = name
        self.age: int = age
    }
}

class Dog(Animal) {
    func sound(self) -> str { return "woof" }
}

class Puppy(Dog) {
    tricks: int = 0
}

d: Dog = Dog("rex", 3)
p: Puppy = Puppy(name="bolt")      # age defaults to 1, tricks to 0
```

Arguments are checked against the inherited signature
(``too many positional arguments in call to `Dog`: expected at most 2, got
3``, ``missing required argument `name` in call to `Dog` ``, unknown
keywords, argument types). A class that declares its own `init` only uses
that one. A class-body default for a field the parent declares
(`sides: int = 4` in a subclass of a class with `sides: int = 0`) also
survives an explicit `base.init(...)`, unless the parent's `init` assigns
the field itself.

Printing an instance of a class without `__str__` shows its fields, the
parent part as a nested `{...}`: `print(Square(3))` with a `Shape` parent
holding `name = "sq"` prints `&{{sq} 3}`. A base-typed value prints its actual
object, and `__str__` (own or inherited) still wins.

For multiple inheritance, name the parent aliases when you need explicit parent
dispatch:

```lammergeier
class Account {
    func init(self, owner: str, tenant: str) {
        self.owner: str = owner
        self.tenant: str = tenant
    }
}

class Flags {
    func init(self, enabled: bool) {
        self.enabled: bool = enabled
    }
}

class ServiceAccount(account: Account, flags: Flags) {
    func init(self, owner: str) {
        account.init(owner, "service")
        flags.init(true)
    }
}
```

If more than one parent provides the same inherited member, unqualified access
such as `self.label()` or `obj.label()` is ambiguous. Override the member on
the child or call through a named parent alias such as `left.label()`.
`base` is only available for the single unnamed-parent case; in classes with
multiple parents, use explicit aliases.

---

## Operator Overloading

Define arithmetic and comparison operators for classes using dunder methods:

```lammergeier
class Vec {
    func init(self, x: int, y: int) {
        self.x: int = x
        self.y: int = y
    }

    func __add__(self, other: Vec) -> Vec {
        return Vec(self.x + other.x, self.y + other.y)
    }

    func __eq__(self, other: Vec) -> bool {
        return self.x == other.x and self.y == other.y
    }
}
```

Supported operators: `__add__`, `__sub__`, `__mul__`, `__truediv__`, `__floordiv__`, `__mod__`, `__pow__`, `__eq__`, `__ne__`, `__lt__`, `__le__`, `__gt__`, `__ge__`, `__and__`, `__or__`, `__xor__`, `__contains__`, `__getitem__`, `__setitem__`, `__inc__`, `__dec__`.

Operator methods are instance methods. Binary/comparison methods take exactly
one operand after `self`; `__neg__`, `__invert__`, `__inc__`, and `__dec__`
take none; `__setitem__` takes key and value. Comparison and containment
methods return `bool`. The semantic checker uses those signatures at operator
sites, so `vec + 1` is rejected when `__add__` expects another `Vec`, while the
declared return type flows into assignments and chained expressions. Unknown
or `any` operands retain the dynamic fallback. The left operand may be any
expression of the class: a variable, a constructor or function call
(`make(1) + make(2)`), a static or instance method call
(`Money.of(1) + a.plus()`), a list element or a `?` payload.

### Postfix `++` / `--`

Plain integers use the Go-native postfix operator — `i++` emits
`i++` in Go directly. Classes may opt in to the shape by defining
`__inc__` / `__dec__`; the methods must return the new value because
the transpiler rewrites `c++` to `c = c.Inc()`:

```lammergeier
class Counter {
    func init(self, n: int) { self.n: int = n }
    func __inc__(self) -> Counter { return Counter(self.n + 1) }
    func __dec__(self) -> Counter { return Counter(self.n - 1) }
}

func main() {
    c: Counter = Counter(0)
    c++       # -> c = c.Inc()
    c++
    c--
}
```

`++` / `--` are *statements*, never expressions — you can't embed
them in a larger expression (matching Go's rules).

---

## Static Members

Use the `static` keyword for package-level functions and shared
class-level variables associated with a class. `static` and `private`
start a declaration, so they cannot name a variable: `static: int = 1`
is a syntax error whose help reads `` `static` is a keyword: choose another
name.``

```lammergeier
class MathHelper {
    static calls: int = 0
    private static prefix: str = "math"

    static func square(x: int) -> int {
        MathHelper.calls += 1
        return x * x
    }

    static func label() -> str {
        return MathHelper.prefix + "-" + str(MathHelper.calls)
    }
}

func main() {
    print(MathHelper.square(5))  # 25
    print(MathHelper.calls)      # 1
    print(MathHelper.label())    # math-1
}
# Output:
# 25
# 1
# math-1
```

Static variables are accessed as `ClassName.field`. Public static
variables can be read and assigned from normal code; `private static`
variables use the same spelling inside Lam code but emit as unexported
Go package variables. A static variable without an initializer uses the
Go zero value for its type, which makes singleton holders straightforward:

```lammergeier
class Config {
    private static instance: Config

    static func get() -> Config {
        if Config.instance == None {
            Config.instance = Config()
        }
        return Config.instance
    }
}
```

Static methods behave like module functions in every other respect: they
may be generic (`static func run[T](fn: func(int) -> Result[T]) ->
Result[T]`), use `try` / `catch` with a `throw` in the handler and a
`return` inside the body, and return a value of their result type
(`return Hooks.page()` in a `-> html`; the same holds for instance-method
calls such as `return self.title()`).
`Class.method` without a call is the method as a function value, private
statics included (`Hooks.run(Hooks.double)` inside the module declaring
`private static func double`); its type has the declared parameter and
result types in full, so `Handlers.count` with `count(where: str, items:
list[Item]) -> int` fits a `func(str, list[Item]) -> int` parameter. A
private static is visible only in its module, as a value too.

A static member lowers to the Go package-level function or variable
`<Class>_<member>` (`MathHelper_square`, `MathHelper_calls`). When that is
also the Go name of another definition anywhere in the program — a class
`Site_make` next to `Site.make`, a function `site_list()` (Go `Site_list`)
next to `Site.list`, another class's static (`A_b.c` next to `A.b_c`) — the
definition keeps its name and the static becomes `Site_make__static`; a const
or variable named like a static (`const Site_count` next to `static count`)
gives way instead and gets a module-qualified Go name. Lam code is unaffected,
in one module and across modules. Raw `go!` code of a module that does not see
the other definition keeps calling `Site_make()`; where both are visible,
`Site_make` is the other definition and the static is
`LAMMERGEIER.Site.make()` (or `Site_make__static()`).

---

## Interfaces

Define interfaces with required method signatures:

```lammergeier
interface Drawable {
    func draw(self) -> str
}

class Circle {
    func init(self, r: int) {
        self.r: int = r
    }

    func draw(self) -> str {
        return f"Circle({self.r})"
    }
}
```

Conformance is structural: a class with the required method set can be passed to
an interface-typed parameter without an explicit declaration. An interface
is not a class and cannot be listed as a base (`class Circle(Drawable)` is a
compile error saying so); the class simply defines the interface's methods. Interface methods
may spell the receiver (`func draw(self) -> str`) or omit it (`func draw() ->
str`); either way `self` is not counted as a parameter. An interface may
be empty (`interface Marker { }`); every value conforms to it. An interface
value is accepted where another interface is expected when it has every
method of it with the same signature (a `SqlTx` with `exec` and `commit`
where a `Sql` with `exec` is expected), as in Go. Imported
interfaces work the same way. The importing module carries the interface's
method metadata across the package boundary, so callers may import only the
concrete class and a function whose signature uses that interface. Interfaces
may also declare parameter- and return-type overload sets; implementations must
provide every signature, and contextual return dispatch works through an
interface receiver.

An interface method may declare default values. A call through the interface
(a parameter, local, field, list element or lambda parameter typed by it)
fills the interface's declared defaults and accepts keyword arguments, also
when the interface and the implementing class live in other modules. A member
chain through such a value keeps the interface's declared return types:
`self.db.table("t").whereRaw("x")` with a field `db: DbConn` fills
`whereRaw`'s default, and `for row in self.db.query(q)? { ... }` ranges over
the typed rows:

```lammergeier
interface Named {
    func name(suffix: str = "") -> str
}

func describe(n: Named) -> str {
    return n.name() + " " + n.name(suffix="!")   # name("") and name("!")
}
```

Implementations should declare the same defaults
(`func name(self, suffix: str = "") -> str`) so direct calls on the class
behave like calls through the interface.

---

## Private Members

Use the `private` keyword for unexported (Go lowercase) names:

```lammergeier
private func helper(x: int) -> int {
    return x * 2
}

class MyClass {
    private func internal(self) -> str {
        return "internal"
    }
}
```

Since 5.0.0 a module-level constant or class can be private too:
`private const NAME: T = value` and `private class Name { ... }`.

```lammergeier
# shapes.lam
private const Sides: int = 4

private class Corner {
    func init(self, x: int, y: int) {
        self.x: int = x
        self.y: int = y
    }
}

class Square {
    func init(self, size: int) {
        self.corner: Corner = Corner(0, 0)
        self.size: int = size
    }

    func perimeter(self) -> int {
        return Sides * self.size
    }
}
```

Where the private names are available:

- inside the declaring module only, like a `private func`: every function,
  class, method and constant of the module may use them (constructors,
  inheritance, generic arguments, defaults, f-strings);
- they are not importable: `from shapes import Sides` is an error
  (``private symbol `Sides` from module `shapes` is not visible for import``),
  and through a module alias (`import shapes as s`) `s.Sides`, `s.Corner(...)`
  and a type `s.Corner` are errors (``private const `s.Sides` is not visible
  outside its module``);
- the public names of the module stay importable, and a value of a private
  class can still reach other modules through them (a public field or return
  value) without its class being nameable there;
- `private const` and `private class` are module-level declarations: inside a
  block (a function body, a class body) they are a syntax error.

---

## Async / Await

Async functions run as goroutines and return one-slot buffered handles. The
same lowering applies to top-level functions, instance methods (including
methods on generic receivers), and static or private class methods:

```lammergeier
class Loader[T] {
    func init(self, fallback: T) {
        self.fallback: T = fallback
    }

    async func fetch(self, value: T) -> T {
        return value
    }

    static async func doubled(value: int) -> int {
        return value * 2
    }
}

func main() {
    loader: Loader[str] = Loader[str]("missing")
    pending = loader.fetch("ready")  # starts immediately
    doubled: int = await Loader.doubled(21)
    result: str = await pending       # awaiting later is supported
    print(f"{result}: {doubled}")
}
```

Calling an async callable starts its goroutine immediately; `await` may be used
at the call site or later on the returned handle. The declared payload type is
preserved, including `Result[T]`. Each invocation creates an independent handle
with capacity one, so a completed task can publish its result before its caller
is ready to await it. Async functions without a return type can be awaited too;
`await` then simply waits for the body to finish.

An exception raised inside an async function (directly or by anything it
calls) does not crash the program: it is captured and **re-raised at the
`await`** that collects the handle, so an ordinary `try`/`catch` around the
`await` handles it, typed clauses included:

```lammergeier
async func load(id: int) -> str {
    if id < 0 {
        raise ValueError(f"bad id {id}")
    }
    return f"item {id}"
}

func main() {
    pending = load(-1)
    try {
        print(await pending)
    } catch ValueError as e {
        print(f"failed: {e}")    # failed: ValueError: bad id -1
    }
}
# Output:
# failed: ValueError: bad id -1
```

An exception in a task that is never awaited is not lost: it is printed to
stderr (`Task exception was never retrieved: ValueError: bad id -1`, like
Python's asyncio) when the task's handle is garbage-collected without an
`await` (a fire-and-forget task in a long-running server is reported while it
runs), or when `main` returns for the handles still alive then; the exit
status is unchanged. An exception raised after the task already returned its
result (by a `defer`) cannot reach an `await`: it is reported at once. A task
still running when `main` returns is abandoned silently.

`await` needs the handle returned by an async call. Keep handles in an
unannotated local or list (`tasks = [load(1), load(2)]`, or with async
methods `[worker.run(1), other.run(2)]`, `[Loader.doubled(1)]`) so their type
is known; awaiting a value typed `any` (an element of a `list[any]`) is a
compile-time error.

`lamconcurrency.Channel` and `lamactor.Mailbox` use the same operation names:
`send` / `receive` block, `asyncSend` / `asyncReceive` return awaitable handles,
and `offer` / `poll` decide immediately. All six operations preserve explicit
`Result` outcomes rather than masking closed, empty, or full states.

---

## Control Flow

### If / Elif / Else

```lammergeier fragment
if x > 0 {
    print("positive")
} elif x == 0 {
    print("zero")
} else {
    print("negative")
}
```

Conditions of `if`, `elif` and `while` must be `bool`: Lam has no
truthiness, so `if xs { }` on a list is a compile error (write
`if len(xs) > 0`), as are numbers (`n != 0`), references (`u != None`;
also a call returning a class or interface instance: `if f.find("a")` is
reported with the hint `f.find("a") != None`) and `json` values
(`if bool(payload.ok)`). The same holds for the operands of `not`, `and`
and `or` and for the condition of a ternary.

### Single-Statement Blocks

For concise one-liners, braces can be omitted:

```lammergeier fragment
if x > 0 print("positive")
for i in range(3) print(i)
while running doWork()
if a > b print("a")
elif a == b print("equal")
else print("b")
```

These are automatically expanded to braced blocks by the preprocessor.

### For Loop

```lammergeier fragment
for i in range(10) {
    print(i)
}

for item in items {
    print(item)
}

for i in range(0, 10, 2) {
    print(i)  # 0, 2, 4, 6, 8
}
```

A single target over a dict or set receives keys:

```lammergeier
counts: dict[str, int] = {"a": 1, "b": 2}
for key in counts {
    print(counts[key])
}

ids: set[int] = {5, 8, 13}
for id in ids {
    print(id)
}
```

Use a tuple target when you want both dict keys and values:

```lammergeier fragment
for key, value in counts {
    print(key + "=" + str(value))
}
```

Over a list of tuples (or of nested lists), a tuple target unpacks each
element, like Python; `_` skips a position:

```lammergeier
pairs: list[tuple[str, int]] = [("a", 1), ("b", 2)]
for name, score in pairs {
    print(f"{name}: {score}")
}
```

Each name has the declared type of its position (`name` is a `str`, `score`
an `int`, also when the list comes from a call, a method or a field), and a
single name binds the whole tuple (`for pair in pairs`: `pair[1]` is an
`int`). A target with another number of names than the tuple has positions
is an error (`for target expects 3 values, but iterable yields 2`). Targets
do not nest (`for n, (a, b) in rows` is an error: bind the inner tuple to
one name and unpack it in the body).

### While Loop

```lammergeier fragment
while x > 0 {
    x -= 1
}
```

---

## For-Else / While-Else

The `else` block runs only if the loop completes without `break`:

```lammergeier fragment
# For-else: check if number is prime
for i in range(2, n) {
    if n % i == 0 {
        print("not prime")
        break
    }
} else {
    print("prime")
}

# While-else
while i < 10 {
    if items[i] == target {
        print("found")
        break
    }
    i += 1
} else {
    print("not found")
}
```

---

## Match / Case

Pattern matching on values, sequences, mappings and class instances:

```lammergeier fragment
match command {
    case "start" {
        print("starting")
    }
    case "stop" {
        print("stopping")
    }
    case _ {
        print("unknown")
    }
}
```

A case may carry a guard: `case <pattern> if <condition>` matches only when
the pattern matches **and** the condition is true; otherwise the next case is
tried. A capture pattern is bound before its guard is evaluated:

```lammergeier fragment
match n {
    case 0 { print("zero") }
    case x if x < 10 { print(f"small {x}") }
    case _ { print("large") }
}
```

Cases are tried top to bottom and the first match runs; the subject is
evaluated once. Supported patterns:

| Pattern | Example | Matches |
|---------|---------|---------|
| literal | `case 0`, `case -2`, `case 1.5`, `case "a"`, `case 'a'`, `case True`, `case None` | an equal value (single-quoted strings are strings; numbers compare numerically on `any`/`json`, so `case 2` matches `2.0`) |
| wildcard | `case _` | anything, binds nothing |
| capture | `case other` | anything, binds it to `other` |
| value | `case Color.RED`, `case config.LIMIT` | equality with a dotted name (a static field, module constant, …); a bare name is always a capture |
| or | `case 1 \| 2 \| 3`, `case [x, 0] \| [0, x]` | any alternative; every alternative must bind the same names |
| `as` | `case "b" as v`, `case [x, y] as pair`, `case (1 \| 2) as small` | the inner pattern, binding the matched value too |
| sequence | `case []`, `case [x, y]`, `case (a, b)`, `case [first, *rest]`, `case [*init, last]` | a list or tuple (also inside `any` / `json`) of that length; `*name` (at most one) collects the remaining elements into a list, `*_` ignores them. Strings are not sequences |
| mapping | `case {"kind": k}`, `case {"op": "add", **rest}` | a dict (or `json` object / string-keyed dict in `any`) containing the keys; extra keys are allowed and `**rest` collects them |
| class | `case Point(x=0, y=y)`, `case Point(px, py)`, `case Circle()` | an instance of the class or of a subclass (declared in any module); on a base-typed subject a subclass pattern downcasts, binding the subclass view; keyword sub-patterns match fields, positional ones match fields in declaration order (class-body fields, then the `self.x` assignments of `init`) |
| interface | `case Drawable() as d` | a value implementing the interface |
| builtin type | `case int(n)`, `case str(s)`, `case float(f)`, `case bool(b)`, `case list(xs)`, `case dict(d)`, `case json(j)` | a value of that type; the optional sub-pattern sees the narrowed value (`int(n)` binds an `int` even when the subject is `any` or `json`) |

Patterns nest freely and every kind combines with a guard. Names bound by a
pattern are visible in its guard and its body only (not in other cases, not
after the `match`) and take the type of what they matched: elements of a
`list[int]` are `int`, a `*rest` of a `list[str]` is a `list[str]`, fields
take their declared types, sub-values of `json` stay `json`, and parts of an
`any` value are `any` (narrow them with `int(n)`, `str(s)`, … or a class
pattern). A class pattern narrows an `as` name to the class
(`case Point() as p` gives a `Point`).

```lammergeier
class Point {
    func init(self, x: int, y: int) {
        self.x: int = x
        self.y: int = y
    }
}

func describe(value: any) -> str {
    match value {
        case 0 | None { return "nothing" }
        case Point(x=0, y=0) { return "origin" }
        case Point(x, y) if x == y { return f"diagonal {x}" }
        case [int(a), int(b)] { return f"pair sum {a + b}" }
        case [first, *rest] { return f"list starting {first}, {len(rest)} more" }
        case {"kind": str(kind), **rest} { return f"kind={kind} with {len(rest)} fields" }
        case str(s) as text { return f"text of {len(s)}: {text}" }
        case other { return "other" }
    }
}

func command(payload: json) -> str {
    match payload {
        case {"op": "add", "items": [first, *more]} { return f"add {first} and {len(more)} more" }
        case {"op": "delete", "id": int(id)} if id > 0 { return f"delete {id}" }
        case _ { return "unknown" }
    }
}
```

`case _` and an unguarded capture (`case other`) match everything: a
`match` ending with one returns on every path when all its cases do, and
later cases are reported as unreachable. `break` and `continue` inside a
case body act on the enclosing loop. The semantic checker rejects patterns
that can never match the subject's static type (`case "a"` on an `int`, a
sequence pattern on a `str`, a class pattern on an unrelated class), a name
bound twice in one pattern, or-pattern alternatives binding different
names, more than one `*name`, unknown classes or fields, non-string mapping
keys on `any` / `json` subjects, and class patterns on generic classes
unless the subject is typed `Box[...]`.

---

## List Comprehensions

Create lists with inline expressions and optional filters:

```lammergeier fragment
# Basic
squares: list[int] = [x * x for x in range(10)]

# With filter
evens: list[int] = [x for x in range(20) if x % 2 == 0]

# Tuple and dictionary iteration expose element/key-value target shapes.
labels = [label for number, label in pairs]
entries = [key for key, value in table]
```

The semantic checker validates comprehension target arity and propagates
iterable element types into the result/filter expressions. A scalar iterable
cannot bind `a, b`; a `tuple[A, B]` element cannot bind three names, and a
single name binds the whole tuple (`[p for p in pairs]` is a
`list[tuple[A, B]]`, `{p[0]: p[1] for p in pairs}` a dictionary). Tuple
iteration targets lower consistently in list, set, and dictionary comprehensions.
The one nested target is `i, (a, b)` over `enumerate(pairs)`; any other
nested tuple target is an error.

---

## Multidimensional Comprehensions

Multiple `for` clauses for cartesian products:

```lammergeier
pairs: list[int] = [x * y for x in range(3) for y in range(3)]

# With filter
filtered: list[int] = [x + y for x in range(5) for y in range(5) if x != y]
```

---

## Dictionary Comprehensions

Create dictionaries inline:

```lammergeier
squares: dict[int, int] = {i: i * i for i in range(6)}
even_sq: dict[int, int] = {i: i * i for i in range(10) if i % 2 == 0}
```

---

## Set Literals & Comprehensions

A `{ ... }` literal whose entries are bare values (not `key: value`
pairs) builds a set. Sets compile to Go's `map[K]bool` form, so
they are unordered, deduplicate on insertion, and iterate cheaply:

```lammergeier
flags = {"new", "active", "active", "stale"}
print(len(flags))               # 3 — duplicates collapsed
for f in flags { print(f) }     # iteration order unspecified

# Set comprehension — same braces, but with a `for` clause.
unique_squares = {x * x for x in range(-2, 3)}   # {0, 1, 4}
print(len(unique_squares))      # 3
```

An unannotated `{}` is an empty dict. Where a `set[T]` is expected — an
annotated variable or field (`flags: set[str] = {}`), a reassignment of a
`set[T]` variable, a `-> set[T]` return or a `set[T]` parameter — `{}` is
an empty set. A `{key: value}` literal with entries is always a dict.

Set literals and comprehensions also use surrounding type context. A direct
call such as `takeIds({1, 2})`, where `takeIds` expects `set[int]`, lowers to
Go's `map[int]bool` representation rather than the untyped fallback
`map[interface{}]bool`; annotated declarations, reassignments, returns, and lambda
returns behave the same way.

Membership uses the set key type, so `x in someset` and `x not in someset`
compile to a Go map-key presence check. Sets are not indexable from Lam code;
the `map[K]bool` representation is a transpilation detail. The same `in`
syntax also works for lists, dict keys, and strings.

Sets have the usual operations. `set()` is an empty set (typed by the
annotation or parameter it initialises; `set(xs)` builds one from a list or
another set); the operators return a new set and leave their operands
unchanged, their augmented forms update the variable:

```lammergeier
tags: set[str] = set()
tags.add("go")              # insert (no-op when present)
tags.add("lam")
tags.discard("rust")        # remove when present
tags.remove("go")           # remove; raises KeyError when missing
print(tags.contains("lam"), len(tags))   # true 1

a: set[int] = {1, 2, 3}
b: set[int] = {3, 4}
print(len(a | b), len(a & b), len(a - b))  # union 4, intersection 1, difference 2
a |= b                      # also &=, -=
```

Both operands of `|`, `&` and `-` must be sets of the same element type
(``operator `|` is not defined for `set[int]` and `set[str]` ``), and the
argument of `add` / `remove` / `discard` / `contains` must have the element
type.

---

## Tuple / Generator Comprehensions

Wrapping a comprehension in `(...)` produces an iterable that
behaves like a list comprehension, except the parentheses signal
"intended for one-shot iteration" rather than "intended to be
indexed". The transpiler lowers it to a Go slice, so it composes
cleanly with the functional helpers introduced later:

```lammergeier
for n in (x * x for x in range(5)) {
    print(n)                    # 0, 1, 4, 9, 16
}
```

The `[...]` form remains the right choice when you want to index
or slice the result; `(...)` signals that consumers will iterate
once.

A comprehension written as the only argument of a call, without its own
brackets, is the list comprehension: `max(len(n) for n in names)`,
`", ".join(n.toUpper() for n in names)` and `total(x * 2 for x in xs)` (with
`total(xs: list[int])`) pass `[...]`, in f-string slots too. Lam has no
`all()` / `any()` / `sum()` builtins: use the list methods `xs.all(lambda x:
x > 0)`, `xs.any(...)` and `xs.reduce(lambda a, b: a + b, 0)` (the compiler
suggests them).

> **Allocation note.** `(...)` is **not** a lazy generator — it
> lowers to the same "build a `[]T`, then iterate it once" IIFE
> as `[...]`. A `(x for x in range(10_000_000))` will allocate
> 10 million entries before the loop body runs. For truly lazy
> iteration (stream one element at a time, short-circuit via
> `take` / `takeWhile`) reach for the [`lamiter`](#/docs/stdlib?h=lamiter--itert)
> stdlib module or a hand-rolled `yield`-generator function
> ([see Generators](#generators--yield)).

---

## Dictionaries with Non-String Keys

Dictionaries support integer, boolean, and variable keys:

```lammergeier
scores: dict[int, int] = {1: 10, 2: 20, 3: 30}
flags: dict[bool, str] = {true: "yes", false: "no"}
```

---

## Enumerate

Iterate with index and value:

```lammergeier
fruits: list[str] = ["apple", "banana", "cherry"]
for i, fruit in enumerate(fruits) {
    print(f"{i}: {fruit}")
}
labels: list[str] = [f"{i}:{f}" for i, f in enumerate(fruits)]
```

`enumerate(xs, start)` (or `enumerate(xs, start=1)`) numbers from `start`
instead of 0; `start` is evaluated once, before the loop:

```lammergeier fragment
for n, fruit in enumerate(fruits, 1) {
    print(f"{n}. {fruit}")             # 1. apple, 2. banana, ...
}
```

`enumerate` works in `for` loops and comprehensions over lists (also list
literals, whose elements keep their type) and strings (one-character `str`
values with their character position). Iterating a `str` directly
(`for ch in text`) also yields one-character strs. Comprehensions iterate
generators too (`[x for x in gen()]`).

`sorted(xs)` returns a sorted copy (stable); `sorted(xs, key=fn)` orders by
`fn(x)` (a lambda or function reference) and `reverse=true` sorts in
descending order. Values whose type is not an ordered type (`int`,
`float`, `str`, `bool` and the sized numeric types compare directly) are
compared by kind at run time — in `sorted`, `xs.sort()`, `min(xs)` /
`max(xs)` of one list, and with a `key` returning such a value: the
elements of a `list[any]` (also from `Json.toList`, a function result or a
comprehension), of a `list[json]` and of a `list[T]` in a generic function.
Numbers compare numerically (ints and floats
mixed, `[10, 9, 2.5]` sorts as `[2.5 9 10]`), strings by bytes, `false <
true`, and values of different kinds order as `None` < `bool` < number <
`str` < other values (those by their text); `min` / `max` of an empty
list throw a `ValueError`. `min(xs, key=fn)` / `max(xs, key=fn)` (also
`max(a, b, key=fn)`) return the first value with the smallest / largest
`fn(value)` (keys compare like `sorted`'s), with the list's element type
(`max(shapes, key=lambda s: s.area()).name` of a `list[Shape]`):

```lammergeier
words: list[str] = ["ccc", "a", "bb"]
byLength: list[str] = sorted(words, key=lambda w: len(w))   # [a bb ccc]
desc: list[str] = sorted(words, reverse=true)               # [ccc bb a]
mixed: list[any] = [10, "b", 9, None, 2.5]
print(sorted(mixed))                                        # [None 2.5 9 10 b]
```

As in Python, `sorted(s)` of a `set[T]` (a variable, literal, set
comprehension, field, function result or set operation such as `a | b`)
returns a new sorted `list[T]`, and `sorted(d)` of a `dict[K, V]` returns
its keys sorted, as a `list[K]`; `key=` and `reverse=` work as for lists
and the set or dict is unchanged. Sets and dicts have no order, so
elements with equal `key=` values come out in an unspecified order:

```lammergeier
tags: set[str] = {"web", "api", "db"}
ordered: list[str] = sorted(tags)                          # [api db web]
print(",".join(sorted({t.toUpper() for t in tags})))       # API,DB,WEB
ages: dict[str, int] = {"bob": 31, "amy": 27}
for name in sorted(ages) {                                 # amy, then bob
    print(name, ages[name])
}
print(sorted(ages, key=lambda n: -ages[n]))                # [bob amy]
# Output:
# API,DB,WEB
# amy 27
# bob 31
# [bob amy]
```

`reversed(xs)` returns a reversed copy of a list (the same list type; `xs`
is not modified). As in Python, `reversed(s)` of a `str` gives its
characters last first, as a `list[str]` (Python returns an iterator of
characters): `"".join(reversed(s))` reverses a string (like `s.reverse()`)
and `for ch in reversed(s)` walks it backwards. Any other argument (a dict,
a number) is a compile error:

```lammergeier
nums: list[int] = [1, 2, 3]
print(reversed(nums), nums)          # [3 2 1] [1 2 3]
print("".join(reversed("héllo")))    # olléh
for n in reversed(nums) {
    print(n)                         # 3, 2, 1
}
# Output:
# [3 2 1] [1 2 3]
# olléh
# 3
# 2
# 1
```

---

## F-Strings

Formatted string literals embed any Lam expression inside `{...}`.
The interpolation slot is fed back through the regular expression
parser, so chained method calls, indexing, ternaries, null coalescing,
and arithmetic all compose:

```lammergeier fragment
name: str = "Alice"
age: int = 30
print(f"Name: {name}, Age: {age}")
print(f"Sum: {3 + 4}")
print(f"Pi: {3.14159:.2f}")            # Go fmt verb after the colon
print(f"{name.toUpper()}")

# Composite expressions
items: list[int] = [10, 20, 30]
print(f"second={items[1]}")             # 20
print(f"hyp²={3*3 + 4*4}")              # 25

# A None test + null-coalesce
print(f"email={user.email if user != None else 'none'} {nick ?? 'anon'}")
```

The `:fmt` suffix maps directly to a Go `fmt` verb — `{x:.2f}`
becomes `%.2f`, `{n:5d}` becomes `%5d`, etc. Without a suffix the
slot uses `%v` so any value type works. Python's alignment forms map to
Go flags: `{x:>5}` is `%5v` (padded on the left), `{s:<6}` is `%-6v`
(padded on the right), `{x:>8.2f}` is `%8.2f`, `{x:+d}` is `%+d`,
`{x:.2}` is `%.2v` and an empty spec (`{x:}`) is `%v`; a width without an
alignment pads on the left as in Go (`{s:6}`), also for strings. Specs
without a Go verb are compile errors that name the alternative: centering
(`{s:^7}`: use `s.center(7)`), a fill other than a space (`{n:*>6}`), `=`
alignment, digit grouping (`{n:,}`: use `Fmt.grouped(n)`), `z`, `n` and
`%`; so are the conversions `!r` / `!s` / `!a` (use `repr(x)`), the
self-documenting `{x=}` (write `x={x}`), an empty slot `{}` (`{{}}` is a
literal brace) and a slot that is not an expression.

An f-string whose slots are all `str`, `int`, `bool`, `html`, `xml` or
`json` values without a format spec costs one string concatenation (one
allocation of the exact size), not a `fmt.Sprintf` call (which boxes every
value and copies the text through a buffer): `f"{entry}_{size}.avif"` with
`entry: str, size: str` is `entry + "_" + size + ".avif"`. The text is the
same either way. The concatenation uses a slot as is when its type is
declared: a parameter, an annotated local, global or const, a field, a
static field, a call of a function or method declared `-> str` (also
`str(x)`, `str` methods, slices of a `str`, `+` of `str` values, a ternary
of two of them); an `int` / `bool` slot of a declared type is converted
with `strconv` (the text `%v` gives). A slot that is a `str` only by
inference (`x = a + b`, a lambda parameter) goes through a small generic
helper that returns a string without allocating and formats any other
value as `%v` would. Slots of other types (`float`, a generic `T`, `any`,
lists, objects) and slots with a format
spec keep `fmt.Sprintf`. Each slot is evaluated once, calls left to right.
An f-string without slots is a plain string (`f"100%"` is `100%`).

> **Quoting.** A slot may contain string literals in either quote,
> including the f-string's own (``f"{d["k"]}"``, ``f"{",".join(xs)}"``,
> ``f"x={a ?? 'fallback'}"``), with any characters inside them (commas,
> `#`, braces, colons), nested brackets, dict literals and nested
> f-strings; the escaped form (``f"v={d[\"k\"]}"``) still works. A slot
> ends at the `}` closing it outside strings and brackets, and its format
> spec starts at the first `:` outside strings and brackets
> (``f"{d["n"]:.2f}"``). A slot is checked like any other expression:
> undefined names (at their line and column), unknown members and methods
> (``f"{seen.join(" ")}"`` on a list suggests ``" ".join(seen)``) and type
> errors are reported, also in slots holding comprehensions, generator
> arguments and lambdas (``f"{max(len(n) for n in names)}"``,
> ``f"{xs.all(lambda x: x > 0)}"``), including lambdas with a typed head
> or a block body (``f"{xs.all(lambda (x: int) -> bool { return x > 0 })}"``,
> whose braces, colons and strings stay inside the slot).

---

## Markup: html and xml

`html` and `xml` are native types, siblings of [`json`](#native-json): values
are trees of elements, text, comments and declarations, not strings. They are
written directly in code between `<>` and `</>`:

```lammergeier
func card(name: str, price: float, soldOut: bool) -> html {
    return <>
        <article class="card ${'sold-out' if soldOut else ''}">
            <h2>${name}</h2>
            <p>${price}</p>
            <button disabled=${soldOut}>Buy</button>
        </article>
    </>
}

func main() {
    page: html = <><!DOCTYPE html><html><body>${card("Bag & co", 120.5, false)}</body></html></>
    print(page)
}
```

**Literals.** Everything between `<>` and `</>` is markup: plain text is
valid (`<>Hello</>`), so are fragments with several elements, documents with
a `<!DOCTYPE>` or `<?xml?>` prolog, and the empty literal `<></>`. Whitespace
containing a newline right after `<>` and right before `</>` is layout and is
dropped; the rest is kept as written. A literal spans as many lines as
needed and `#` or braces inside it are text, not Lam.

**Which type.** The target decides: an annotation (`doc: xml = <>...</>`), a
parameter, a return type, the element type of a list, the other operand of
`+`, the receiver of a DOM method, or the literal it is written in (inside
`${...}` of an xml literal a literal is xml). With no target it is `html`.

**Slots.** `${expr}` inserts a value, and what it inserts depends on where it
stands:

| Where | Value | Result |
| --- | --- | --- |
| element content | `str`, numbers, `bool` | text, escaped (`<` becomes `&lt;`) |
| element content | `html` / `xml` of the literal's kind | inserted as markup (a copy) |
| element content | class with `__html__` / `__xml__` | its markup |
| element content | `list[...]` of the above | each item in order |
| element content | `None` (a `None` `html`, class reference, `any`...) | nothing |
| element content | `json` | its JSON text |
| attribute value | `str`, numbers, part of a value (`class="a ${b}"`) | text, escaped |
| whole attribute value | `true` / `false` / `None` | bare attribute (`disabled`) / left out |
| `<script>`, `<style>` | `str`, numbers, `json` | JavaScript/CSS text; `json` as JSON |

`${...}` can not stand in a tag or attribute name, a comment, a doctype or a
processing instruction, and an attribute or script value can not be markup:
the compiler reports these. Inserting `html` into an xml literal (or the
reverse) and classes without the matching `__html__` / `__xml__` method are
compile errors too. Write `\$` for a literal dollar sign (`\${x}` stays
`${x}`, e.g. for JavaScript template strings).

**Script and style.** The content of `<script>` and `<style>` is JavaScript
and CSS text, not markup: braces, `<` and quotes mean nothing to the
compiler and nothing is interpreted. A value inserted there can not close
the element (`</` is written `<\/`); insert data as `${json(value)}` or a
`json` value, which is written as JSON.

**HTML is read leniently**, the way hand-written HTML is: void elements
(`<br>`, `<img>`, `<input>`...) need no end tag, `<li>`, `<p>`, `<td>`,
`<tr>`, `<option>`... are closed by the next sibling, stray end tags are
ignored, `<div/>` is written `<div></div>`, self-closing tags inside `<svg>`
and `<math>` stay self-closing, elements are never moved (no `<tbody>` is
added, so `<tr>` fragments work). Character references are read (`&copy;`
is `©`); output escapes only `&`, `<`, `>` (and `"` in attributes).
**XML is checked**: an xml literal must be well formed (the compiler
reports `malformed XML literal`); the prolog, comments, namespace prefixes,
`<a/>` versus `<a></a>` and the case of names are kept.

**Conversions and protocol.** `html(value)` / `xml(value)` convert text
(escaped), numbers, lists and classes implementing
`func __html__(self) -> html` / `func __xml__(self) -> xml`. A string is
never markup by itself: `page: html = "<b>x</b>"` is an error. Markup
received as text is parsed explicitly: `Html.parse(text) -> html` (lenient,
never fails; only for text you trust) and `Xml.parse(text) -> Result[xml]`.
`str(value)`, `print`, f-strings and JSON encoding write the markup text.

```lammergeier
class Product {
    func init(self, name: str) { self.name: str = name }
    func __html__(self) -> html { return <><li>${self.name}</li></> }
    func __xml__(self) -> xml { return <><product>${self.name}</product></> }
}

func main() {
    items: list[Product] = [Product("Bag"), Product("Shoes")]
    menu: html = <><ul>${items}</ul></>
    feed: xml = <><?xml version="1.0"?><catalog>${items}</catalog></>
    print(menu, feed)
}
# Output:
# <ul><li>Bag</li><li>Shoes</li></ul> <?xml version="1.0"?><catalog><product>Bag</product><product>Shoes</product></catalog>
```

**Operators.** `+` and `+=` join markup like strings: `html + html`,
`html + str` and `str + html` give `html` (the `str` is text, escaped); the
same for `xml`. `==` / `!=` compare the markup text. `html + xml`, numbers
and other types are compile errors.

**DOM-style methods.** `select` and `first` take CSS selectors and return
live parts of the value: changing them changes the value they came from.
Methods that change the markup apply to every element of the value they are
called on.

| Method | Result |
| --- | --- |
| `select(selector)` | `list[T]` of matching elements (below the value) |
| `first(selector)` | first match, or an empty value |
| `isEmpty()` | `bool`: no nodes |
| `tag()`, `text()` | name of the first element; all text content |
| `attr(name)`, `hasAttr(name)`, `attrs()` | attribute value (`""` when missing), presence, `dict[str, str]` |
| `hasClass(c)`, `addClass(c)`, `removeClass(c)`, `toggleClass(c)` | `class` handling |
| `setAttr(name, value)`, `removeAttr(name)` | change attributes |
| `setText(text)`, `setInner(content)` | replace the children (text is escaped) |
| `append(content)`, `prepend(content)` | add children (`T`, `str` or a list) |
| `remove()`, `replaceWith(content)` | take the element out of its parent / swap it |
| `children()`, `nodes()`, `parent()` | child elements, top-level nodes, parent element |
| `clone()` | an independent deep copy |

`T` is the receiver's type. Selectors: `tag`, `*`, `#id`, `.class`,
`[attr]`, `[attr=v]` (also `~=`, `^=`, `$=`, `*=`, `|=`), `:first-child`,
`:last-child`, `:only-child`, `:nth-child(n|odd|even)`, `:empty`,
`:not(...)`, the combinators ` `, `>`, `+`, `~` and `,` groups; names match
case-insensitively in html and exactly in xml (`ns|tag` for a prefixed
name). Inserting a value (a slot, `append`, `setInner`...) copies it, so a
component can be reused; `+` keeps the operands' nodes.

The copy is made lazily (copy on write): the inserted elements are shared
until one of the values changes, and only what changes is copied then. A
page built from nested components (page, layout, feed, cards) therefore
does not copy each card once per level, and a fragment can be inserted into
pages built and rendered by concurrent tasks; changing either value later
never shows in the other. A query (`select`, `first`, `children`) on a
composed value makes its tree its own first, as a deep copy would.

```lammergeier fragment
for a in page.select("a[href^=\"https://\"]") {
    a.setAttr("rel", "noopener")
}
page.first("ul.menu").append(<><li>New</li></>)
```

The runtime is the stdlib module `lammarkup`, imported automatically when a
program uses the types. `lamhtml` (`Html`) and `lamxml` (`Xml`) hold parsing
and escaping; `HtmlTemplate.render` returns `html`, `Mail.setHtml` takes
`html`, `lamhttp` sends `html` / `xml` bodies with their Content-Type and
reads responses with `response.html()` / `response.xml()`, and
`@lam/vulture` handlers can return `html`, `xml`, `json` or `str` directly.

---

## Multi-line Expressions

Function calls, collection literals, and parenthesised expressions can
be broken across as many lines as you like. A `(`, `[`, or `{` that is
clearly opening a literal (after `=`, `,`, `(`, `[`, `:`, or an
operator) suspends automatic statement termination until its matching
closer, and trailing commas are tolerated:

```lammergeier fragment
total: int = add(
    1,
    2,
    3,
)

d: dict[str, int] = {
    "a": 1,
    "b": 2,
}

big: int = (1
            + 2
            + 3
            + 4)
```

No special continuation character is required — newlines inside a
balanced `(...)`, `[...]`, or literal `{...}` are treated as whitespace.

---

## Defer Statements

`defer expr` mirrors Go: the expression is scheduled to run when the
enclosing **function** returns (not when the enclosing block or loop
iteration ends), and multiple `defer`s run in LIFO order. A `defer` in a
loop therefore runs once per iteration only when the function returns; use
[`with`](#with-statement) or `try` / `finally` for cleanup at the end of a
block.

```lammergeier
from lamerrors import Result
from lamos import File

func load_config(path: str) -> Result[str] {
    f: File = File.open(path, "r")?
    defer f.close()
    return f.read()
}
```

Bare values are wrapped in an anonymous closure; function calls are
emitted as Go's native `defer call()`, which evaluates the call's arguments at
the `defer`. A call that lowers to a statement (`defer out.append(x)`)
runs in a closure and reads its arguments when it runs.

---

## isinstance

`isinstance(obj, T)` is lowered to a real Go runtime check — not a
placeholder. The compiler picks the right mechanism per target type:

- primitive types (`int`, `float`, `str`, `bool`, `bytes`, …) use a
  two-value type assertion `_, ok := x.(T)`;
- `None` becomes `x == nil`;
- container families (`list`, `dict`, `set`, `tuple`) use
  `reflect.ValueOf(x).Kind()` so they accept any slice/map variant;
- user classes become `_, ok := x.(*MyClass)` because classes compile
  to pointer-to-struct values;
- interfaces become `_, ok := x.(MyInterface)`;
- a tuple of types — `isinstance(x, (int, str, MyClass))` — OR-combines
  the individual tests.

```lammergeier
v: any = 42
print(isinstance(v, int))              # true
print(isinstance(v, (int, str)))       # true
print(isinstance([1, 2, 3], list))     # true
print(isinstance(None, None))          # true
```

On a `json` value, `isinstance` tests the JSON value it holds (`int` /
`float` / `str` / `bool`, `list` for an array, `dict` for an object, `None`
for `null`). `isinstance(x, None)` is `x == None`: always false for a value
type (a `str`, an `int`... is never `None`).

### Narrowing

Where `isinstance(x, T)` is known to hold, a local or parameter `x` *is* a
`T`: its fields and methods are reachable and it is accepted where a `T`
is expected, with no cast or `match`:

```lammergeier fragment
func describe(s: Shape) -> str {
    if isinstance(s, Circle) {
        return f"circle r={s.r}"          # `s` is a Circle here
    } elif isinstance(s, Square) {
        return f"square {onlySquare(s)}"  # `func onlySquare(sq: Square)`
    }
    return s.name                         # a Shape again
}

func side(s: Shape) -> int {
    if not isinstance(s, Square) {
        return 0                          # early-exit guard...
    }
    return s.side                         # ...narrows the rest of the block
}
```

The test holds in:

- the branch of `if isinstance(x, T)` / `elif isinstance(x, T)`, and the
  `else` of `if not isinstance(x, T)`;
- the rest of the block after an `if` whose branches all exit (`return`,
  `raise`, `continue` or `break`): `if not isinstance(x, T) { continue }`;
- the right operand of `and` (`isinstance(x, T) and x.side > 0`) and of
  `or` after a negated test (`not isinstance(x, T) or x.side > 0`);
- the branches of a ternary (`x.side if isinstance(x, T) else 0`);
- the body of `while isinstance(x, T) ...`;
- the result of a filtered comprehension
  (`[s.side for s in shapes if isinstance(s, Square)]`).

Conditions combine with `not`, `and` (every test of a true `and` holds) and
`or` (every negated test of a false `or` holds).

A `None` comparison is the same test as `isinstance(x, None)`. A
reference keeps its type (there is no optional type to narrow from), but
after `if u != None`, `if u == None { return ... }` or in the right operand
of `u != None and ...` the local is known not to be `None`, so its members
are used without the run-time `None` check
([What can be `None`](#what-can-be-none)), in functions, methods, static
methods and lambdas alike:

```lammergeier fragment
func label(u: User) -> str {
    if u == None {
        return "nobody"
    }
    return u.name                         # no `None` check here
}
```

What a value narrows to:

| Declared type of `x` | Test | `x` becomes |
|---|---|---|
| a class `Shape` | a subclass `isinstance(x, Square)` | `Square` (calls still run the overrides of the object's class) |
| `any`, a type parameter | `int` / `float` / `str` / `bool` | that type |
| `any` | `list` / `dict` | `list[any]` / `dict[str, any]` |
| `any`, an interface | a class or an interface | that class / interface |
| a class, an interface | `not isinstance(x, None)`, `x != None`, `x is not None` (and the `else` / guard side of `x == None`, `x is None`; `None` may be on either side) | the same type, known not to be `None` (members skip the `None` check) |
| `json` | `int` / `float` / `str` / `bool` | that type (a JSON array or object stays `json`) |
| any | a tuple of classes `(Square, BigSquare)` | their nearest common class, when narrower than the declared type; a tuple mixing builtins narrows nothing |

Narrowing never applies to:

- a variable assigned anywhere in the narrowed region (the branch, the loop
  body, the rest of the block after a guard, the operand): it keeps its
  declared type there; bind the narrowed value to a new name instead;
- fields (`self.shape`, `holder.shape`): another call could change them
  between the test and the use; copy the field to a local first
  (`s: Shape = self.shape` then `if isinstance(s, Square)`; after `if
  self.owner == None { return ... }`, `self.owner.name` is still checked
  for `None` at run time);
- module globals, and locals a nested function rebinds (`nonlocal x`), for
  the same reason;
- a `list` / `dict` narrowed from `any` that the region changes in place
  (`xs.append(v)`, `d[k] = v`): the narrowed view may be a converted copy;
- a variable read by a `go!` block in the region (raw Go sees the declared
  Go type);
- an `and` / `or` operand, ternary branch or comprehension result that uses
  `?` (test the value in an enclosing `if` instead);
- generic classes (`isinstance(x, Box)` gives no type arguments).

The unknown-member error on such a variable or field says why it is not
narrowed. Outside the region the variable keeps its declared type.

---

## String Repetition

`*` repeats a string (`str * int` or `int * str`); a negative count gives
`""`. `s *= n` repeats in place. Other operand types are a semantic error.

```lammergeier
rule: str = "-" * 40
title: str = 3 * "ab"        # "ababab"
s: str = "ha"
s *= 2                       # "haha"
```

F-string interpolations may contain the escaped delimiter quote:
`f"{table[\"key\"]}"`.

## Multiline Strings

Triple-quoted strings (compiled to Go backtick strings):

```lammergeier
msg: str = """Hello
World
Multiple lines"""
print(msg)
```

---

## Primitive-Type Methods

Built-in method calls on strings and lists (e.g.
`"hello".toUpper()`, `xs.append(v)`, `xs.map(fn)`) don't come
from a class declaration —
Go's `string` and `[]T` types don't have methods of their own.
Instead the transpiler pattern-matches the `.<method>()` call site
at compile time:

- **String methods** lower to a call into the `lamstrings`
  standard library — `"hi".toUpper()` becomes
  `Strings_toUpper("hi")`, `s.split(",")` becomes
  `Strings_split(s, ",")`, and so on. The dispatch *names match
  the lamstrings static-method names exactly* (`toUpper`, `trim`,
  `startsWith`, `index`, …) — there's no Python-style alias
  layer, so the language reads the same way whether you call
  `"hi".toUpper()` or `Strings.toUpper("hi")`. The Go-side
  behaviour lives in `lib/lamstrings.lam`, one source of truth
  for every dispatched method, so overriding or extending a
  built-in is just an edit in that file. The
  compiler driver auto-injects `from lamstrings import Strings`
  into the import worklist whenever any of the dispatched names
  appears in your source — direct or transitive — so callers
  never need to write the import explicitly.
- **List methods** (`length` / `append` / `map` / `filter` /
  `any` / `all` / `foreach` / `reduce` / `sort` / …) lower to
  either a Go primitive (`len(xs)`, `append(xs, 4)`) or an inline
  IIFE that builds the result. Lists don't go through a stdlib
  library — there's no `Lists` class to host them — but the dispatch
  convention is the same: the transpiler picks the lowering only when
  the receiver is genuinely a `list[T]`.

The rewrite fires only when the receiver is known to be of the
right primitive type (either because its declared annotation is
`str` / `list[T]`, or because we inferred the type from the
expression shape). If the receiver is an instance of a user class
that happens to define a method with the same name — say a
`Counter` with its own `.count()` — the built-in rewrite steps out
of the way and the user method wins.

```lammergeier fragment
# Strings — lower to lamstrings.Strings static methods.
s: str = "  hello, WORLD  "
print(s.toUpper())                 # Strings_toUpper(s)
print(s.split(","))                # Strings_split(s, ",")
print("hi".startsWith("h"))        # Strings_startsWith("hi", "h")
print("banana".index("ana"))       # Strings_index("banana", "ana")
print("name=%s age=%d".format("alice", 42))
                                   # Strings_format("name=…", "alice", 42)

# Lists.
xs: list[int] = [1, 2, 3]
xs.append(4)                       # xs = append(xs, 4)
print(xs.length())                 # len(xs)
doubled: list[int] = xs.map(lambda x: x * 2)
                                   # IIFE that builds a new []int
print(xs.any(lambda x: x > 2))     # IIFE with early return -> bool
sorted: list[int] = xs.sort()      # sorted copy; xs is unchanged
xs = xs.sort(inplace=true)         # sort in-place and return xs
desc: list[int] = xs.sort(compare=lambda a, b: a > b)
byLen: list[str] = words.sort(key=lambda w: len(w))
                                   # stable sort by a key (also positional:
                                   # a one-parameter callback is a key)
both: list[int] = xs + [5, 6]      # a new list; xs is unchanged
xs += [7]                          # xs = append(xs, 7)
```

`a + b` on two lists builds a new list typed by the element type (neither
operand changes; mixing element types gives a `list[any]`), and `xs += ys`
appends the items of `ys` to `xs`.

The full set of dispatched string methods is `toUpper`,
`toLower`, `trim`, `length`, `trimLeft`, `trimRight`, `replace`, `split`,
`join`, `startsWith`, `endsWith`, `index`, `lastIndex`, `count`, `contains`,
`hasPrefix`, `hasSuffix`, `repeat`, `title`, `equalFold`, `fields`,
`capitalize`, `isAlpha`, `isDigit`, `isAlnum`, `isSpace`, `reverse`,
`center`, `zfill`, `padLeft`, `padRight`, `splitLines`, `splitN`,
`replaceFirst`, `containsAny`, `isEmpty`, `isBlank`, `indent`, `dedent`,
`camelCase`, `pascalCase`, `snakeCase`, `kebabCase`,
`format` — the same identifiers `lamstrings.Strings` exposes as static
methods (`"slots_total".camelCase()` is `"slotsTotal"`). The list methods are `length`, `append`, `pop` (`pop()` removes the
last item, `pop(i)` the item at `i`, negative from the end), `extend`,
`insert`, `sort`, `map`, `filter`, `reduce`, `any`, `all` and `foreach`.
Calling any other method on a `str` or `list[T]` is a compile error with a
hint for the usual Python spelling (`s.find(x)` → `s.index(x)`,
`s.rfind(x)` → `s.lastIndex(x)`, both returning -1 when absent;
`s.upper()` → `s.toUpper()`; `xs.index(x)` / `xs.contains(x)` → `x in xs`
or a loop) and for other languages' string methods, spelled with the call's
own receiver and arguments: `label.substring(0, 2)` → slicing `label[0:2]`
(also `substr`, `slice`), `label.charAt(i)` → indexing `label[i]`,
`a.concat(b)` → `a + b`, `a.equals(b)` → `a == b`, `indexOf` → `index`,
`toUpperCase` → `toUpper`, `includes` → `contains`. The error is reported for
imported modules too (every module of the program gets the semantic check,
see [Module imports and namespaces](#module-imports-and-namespaces)).
See [TRANSPILATION.md](#/docs/transpilation)
for the emission details, including which method names require
at least one argument (`replace` / `split` / `index` / `count` /
`contains` / `format` — a zero-arg call like `qb.count()` falls
through to user-method dispatch so the built-in doesn't silently
emit `Strings_count(o, " ")`).

---

## Comments

Single-line comments with `#`:

```lammergeier
# This is a comment
x: int = 42  # inline comment
```

Multiline documentation comments use the exact delimiters `#-` and `-#`:

```lammergeier
#-
This is a multiline comment.
It can span multiple lines.
-#
```

Whitespace is not allowed inside the closing delimiter: forms such as `-  #`
are syntax errors. `lamc fmt` can repair a spaced closing delimiter to `-#`.

---

## File Management

`File.open(path, mode="r")` returns `Result[File]`. The opened `lamos.File`
owns the underlying handle; `read`, `write`, `readline`, `readlines`, and
`close` also use unsuffixed `Result` contracts. Modes `"r"`, `"w"`, and `"a"`
map to read, truncate/write, and append/create respectively.

```lammergeier
from lamos import File

# Write to file
f: File = File.open("output.txt", "w").unwrap()
f.write("hello world").unwrap()
f.close().unwrap()

# Read from file
reader: File = File.open("input.txt").unwrap()
content: str = reader.read().unwrap()
reader.close().unwrap()

# With statement (auto-close) with an as binding
managed: File = File.open("data.txt").unwrap()
with managed as f {
    content: str = f.read().unwrap()
    print(content)
}

# Line-oriented helpers
lineFile: File = File.open("data.txt").unwrap()
with lineFile as f {
    first: str = f.readline().unwrap()
    lines: list[str] = f.readlines().unwrap()
}
```

---

## Try / Catch / Finally

Exception handling (compiled to Go panic/recover). Uses `catch` (not `except`):

```lammergeier
divisor: int = 0
try {
    result: int = 10 // divisor
} catch e {
    print(f"Error: {e}")      # Error: ZeroDivisionError: integer division or modulo by zero
} finally {
    print("cleanup")
}
```

Dividing by the constant `0` (`10 / 0`, `n // 0`, `n % 0`) is a compile-time error;
a zero divisor at run time raises `ZeroDivisionError` for `/`, `//` and `%`
(ints and floats alike).

Inside the `try` block (or anywhere else in your code) you can raise
an exception explicitly. Both `raise` and `throw` are accepted —
`throw` is purely an alias for users coming from Java/JS/C#:

```lammergeier
func validate(n: int) {
    if n < 0 {
        throw ValueError("n must be non-negative")
    }
}
```

A bare `raise` (or bare `throw`) inside a `catch` re-raises the
currently-active exception, identical to Python.

### Typed catch clauses

A clause can name the exception type it handles. Clauses are tried in
order and **only the first matching clause runs**; `catch e` (or a bare
`catch`) matches anything. An exception that no clause matches keeps
propagating to the enclosing `try` (the `finally` block still runs first):

```lammergeier fragment
try {
    lookup(key)
} catch KeyError as e {
    print(f"missing: {e}")
} catch ValueError as e {
    print(f"bad value: {e}")
} catch e {
    print(f"something else: {e}")
}
```

Matching rules:

- Builtin names follow Python's hierarchy: `Exception` catches everything,
  `LookupError` catches `KeyError` and `IndexError`, `ArithmeticError`
  catches `ZeroDivisionError` and `OverflowError`, `OSError` / `IOError`
  catch `FileNotFoundError`, `RuntimeError` catches `NotImplementedError`,
  and `ValueError` also catches the `ParseError` raised by failed
  `int(...)` / `float(...)` conversions.
- Go runtime faults are classified too: a division by zero is a
  `ZeroDivisionError`, an out-of-range index or slice is an `IndexError`,
  a nil dereference is an `AttributeError` and a failed type assertion is
  a `TypeError`.
- A class name matches instances of that class and of its subclasses
  (declared in any module); an interface name matches any value
  implementing it, and its `as` binding is typed by the interface
  (`catch Notifiable as n { print(n.notice()) }`).

The binding (`as e`) is the raised value itself, as described below. It is
optional: `catch Oops { ... }` filters by the class, interface or builtin
exception `Oops` and binds nothing; any other bare name (`catch err`) is a
catch-all binding.

### Rich exception objects — throw any class instance

`throw` accepts any value, not just strings. A class instance
carries its own fields through `panic`/`recover` intact, so a
handler can either print it via the class's `__str__` or rebind
it to a typed local to reach the metadata directly:

```lammergeier
class ValidationError {
    func init(self, field: str, reason: str) {
        self.field: str = field
        self.reason: str = reason
    }
    func __str__(self) -> str {
        return f"{self.field}: {self.reason}"
    }
}

func parseBody(raw: str) {
    throw ValidationError("email", "missing @")
}

func main() {
    try {
        parseBody("{}")
    } catch err {
        # Default stringer — ``__str__`` fires transparently.
        print(err)                   # email: missing @

        # Rebind to the concrete class to reach fields.
        ve: ValidationError = err
        print(ve.field)              # email
        print(ve.reason)             # missing @
    }
}
# Output:
# email: missing @
# email
# missing @
```

Under the hood a catch-all binding (`catch err`) is the live panic
value (Go `interface{}`). Field access requires naming the class — Lam
inserts the type assertion for you when you write
`ve: ValidationError = err`. The old eager-stringification bind
would have left `err` as a plain `str`, hiding the fields; the
current binding preserves them.

A typed clause binds the class directly: in `catch ValidationError as ve`
the name `ve` is a `ValidationError`, so `ve.field` works without the
rebinding. A clause naming a base class also catches its subclasses, and
`ve` is then the base-typed view of the subclass instance (methods run the
subclass overrides).

### Exceptions vs. `Result` errors — two complementary models

Lam gives you **two** orthogonal tools for the "this operation
might fail" problem. Choose based on how the failure should flow
through your code:

| | **Exceptions** (`raise` / `try`/`catch`) | **`Result` errors** (`Result.Ok` / `Result.Err` / `?`) |
|---|---|---|
| How the failure travels | **Propagates** up the call stack until a matching `catch` handles it, or the program aborts. Intermediate frames need to know nothing about it. | **Must be handled immediately** at every hop — either by propagating with `?`, by pattern-matching, or by converting to a default. A dropped `Result` is a warning. |
| When to reach for it | Truly exceptional conditions: programmer bugs, unrecoverable I/O failures, "this should never happen" invariants. | Expected failure modes you want to force callers to acknowledge: validation errors, missing keys, parse failures, network timeouts. |
| Runtime cost | A panic + `recover` (Go's native mechanism — free on the happy path, but an unwind on the failure path). | A plain tagged struct. No stack unwinding. The ``?`` operator lowers to an `if` check. |
| Interop with Go | Raised values become Go `panic` values; caught by the IIFE wrapping each `try`. | Plain Go structs, usable directly from `go!` blocks. |

The two can be mixed: a function can return a `Result[T]` *and*
raise exceptions for programming-bug class failures. Callers
handle `Result` explicitly and are protected from the panic case
by an outer `try`.

Because exceptions unwind through any number of intermediate
frames without those frames needing to participate, you can catch
an error raised three calls deep with a single `try` at the
top-level:

```lammergeier
func _inner() {
    raise "something broke"
}

func _middle() {
    _inner()               # middle neither catches nor re-throws
}

func main() {
    try {
        _middle()
    } catch e {
        print(f"caught at top: {e}")   # caught at top: something broke
    }
}
# Output:
# caught at top: something broke
```

`Result` errors do *not* auto-propagate: the intermediate
function would have to either call `?` on the inner result or
manually inspect it. That difference is why `Result` is the tool
of choice for flows where every caller should be *forced* to
acknowledge the failure explicitly.

### Recovery is *block*-scoped — execution continues after the catch

When a catch clause successfully handles a raised exception, control
flow resumes with the **next statement after the `try`/`catch`** — just
like Python, JS, Java, etc. There is no hidden function-level skip:

```lammergeier
func describe(n: int) -> str {
    label: str = "unknown"
    try {
        if n < 0 {
            raise ValueError("negative")
        }
        label = "positive"
    } catch ValueError as e {
        label = "fixed"
    }
    # Always runs, regardless of whether the try raised.
    return label + "!"
}

print(describe(-1))   # fixed!
print(describe(7))    # positive!
```

Internally the `try`-with-`catch` block is wrapped in an immediately-
invoked Go closure with a `defer recover()` of its own, so recovery is
local to the block. A `return` inside the `try`/`catch` still
propagates out of the enclosing function — only execution that *would
have fallen off the end of the catch* continues with the post-block
statements.

`finally` runs when its `try` statement ends — after the body, or after the
matching `catch` — also once per iteration when the `try` sits in a loop,
and before a `return`, `break` or `continue` leaves the statement. `return`
(also of several values, `return n, "ok"`), `break` and `continue` work in
the body, in every `catch` clause and in `finally`, and target the enclosing
function and loop as usual, also in nested loops and `try` statements and in
a lambda's or nested function's own loops.

The parts run in Python's order: the body; then, when it raised, the first
matching `catch` clause; otherwise `else`, which runs only when the body
completed (no exception, no `return`, `break` or `continue` left it); and
`finally` last, whichever way the statement is left. An exception raised in
`else` (or in a `catch` clause) is not handled by the same statement's
`catch` clauses: `finally` runs, then it propagates. A `return` in `else`
also runs `finally` before the function returns.

A `return`, `break` or `continue` that leaves a `finally` block replaces
whatever was leaving the statement: it cancels an exception that is
propagating (unmatched by the clauses, or raised in a `catch` or `else`),
a `return` there replaces the body's return value, and a `break` /
`continue` there discards a pending `return`. When `finally` completes
normally, the pending exception, `return` or jump goes on. The compiler
warns about such a jump (Python linters and PEP 765 do too): write it after
the `try` statement when the cancellation is not intended.

```lammergeier fragment
func load(path: str) -> int {
    try {
        return parse(path)          # 1. returns n (finally still runs)
    } finally {
        if cache.closed {
            return -1               # 2. warning: replaces n, cancels an exception
        }
    }
}
```

```lammergeier fragment
for path in paths {
    try {
        if path == "" {
            continue                # finally still runs first
        }
        load(path)
    } catch IOError as e {
        print(f"skipping {path}: {e}")
        continue
    } catch FatalError as _ {
        break
    } finally {
        print(f"done with {path}")
    }
    loaded += 1
}
```

A `break` / `continue` must be in a loop of the same function: a loop around
a lambda or nested function does not count (a compile error).

> **Exceptions vs. errors.** `raise`/`throw` are for *exceptional*
> situations that should unwind the call stack (programmer mistakes,
> impossible states, OS-level failures). For *expected* failure modes
> that the caller is meant to handle inline, prefer the `Result`-based
> error system covered next — see [Errors & Results](#errors--results).

---

## Errors & Results

Lam ships a structured error-handling system in the standard library
that complements `try`/`catch`. Where exceptions unwind the stack on
unexpected failures, `Result`-based errors are *values* the caller
inspects, with built-in syntax for ergonomic propagation.

The system has three pieces:

- The `Result` and `Error` classes from the `lamerrors` module.
- The `?` operator that short-circuits a function on a `Result.Err`.
- The `do { } catch err { }` block that catches propagated errors
  locally instead of bubbling them to the enclosing function.

### `Result` and `Error`

Import them from `lamerrors`:

```lammergeier
from lamerrors import Result, Error

func parseInt(s: str) -> Result[int] {
    if s == "1" {
        return Result.Ok(1)
    }
    return Result.Err(Error("ParseError", f"cannot parse: {s}"))
}
```

Construction goes through the static factories so the
`value`-or-`error` invariant is explicit at every call site:

| Form                              | Result                                                  |
|-----------------------------------|---------------------------------------------------------|
| `Result.Ok(v)`                    | success result; `.value = v`, `.error = None`           |
| `Result.Err(e)`                   | error result; `.value = None`, `.error = e`; `e` is `any` |
| `Error(kind, message)`            | structured error with a kind tag and human message      |
| `Error(kind, message, cause)`     | error chain — `cause` is the wrapped lower-level error  |

Inspection is by methods or fields, whichever reads better:

| Form              | Meaning                                                 |
|-------------------|---------------------------------------------------------|
| `r.ok()`          | `True` iff this is a success result                     |
| `r.value`         | the contained value (`any`)                             |
| `r.error`         | the error or `None` (`any`)                             |
| `r.error.kind` / `.message` / `.cause` | the error viewed as an `Error` (another value as `Error("", str(v), v)`) |
| `r.unwrap()`      | the value, or panic with the error                      |
| `r.unwrapOr(x)`   | the value, or `x` if this is an error                   |

`Result` remains non-generic at runtime — `value` and `error` are
`any` — but signatures may carry one payload annotation such as
`Result[int]`. The compiler uses that annotation for semantic inference,
including unannotated assignments such as `document = loadDocument()?`,
and erases it to the same Go `*Result` representation as bare `Result`.
The generated unwrap includes the payload's Go assertion, so inferred
class receivers remain concrete rather than leaking `interface{}`. Public
payload-class metadata is loaded from the function's module without binding
that class in user scope, so importing `loadDocument` does not require a
second, otherwise-unused `Document` import.
Direct `.value` and `.error` reads remain `any`. `unwrap()` and
`unwrapOr(...)` keep the payload type wherever it is statically known — on a
local or parameter annotated `Result[T]`, or on a call to a function or method
declared `-> Result[T]` (overloads resolve to the called variant) — so inline
uses such as `if r.ok() and r.unwrap()`, `n.unwrap() + 1`,
`len(names().unwrap())` or `for x in load().unwrap()` type-check. When the
payload is unknown or `any`, the value stays dynamic (`any`), and an annotated
assignment, enclosing return, typed call argument, or typed collection element
still supplies context for the Go assertion. `Result.Ok(...)` likewise shapes
collection literals, comprehensions and ternaries from the declared payload, so
`return Result.Ok(["a", "b"])` in a `-> Result[list[str]]` function stores a
`list[str]`. The value wrapped by `Result.Ok(x)` must fit the declared payload
when it is returned from a function or lambda declaring `Result[T]` or
assigned to a variable annotated `Result[T]`: `return Result.Ok(Json.encode(v))`
in a `-> Result[str]` is a compile error, because `Json.encode` already
returns `Result[str]` and the caller's `unwrap()` would find a `Result` where
it expects a `str`; write `Result.Ok(Json.encode(v)?)` or `return
Json.encode(v)`. `Result[any]`, a bare `Result`, `Result[Result[T]]` and
generic payloads accept any value that fits them. A `Result[any]` (from a
dynamic reader) may be returned or assigned as a `Result[T]`, like an `any`
value assigned to a `T`; two different payloads (`Result[DateTime]` where a
`Result[str]` is expected) are an error: re-wrap the error with
`Result.Err(r.error)`. A value that fits only
through a conversion is converted: `Result.Ok(1)` in a `Result[float]` holds
`1.0`, and `Result.Ok(Circle())` in a `Result[Shape]` holds the `Shape` view
of the circle (overridden methods still dispatch to `Circle`); `unwrap()`,
`unwrapOr(...)` and `?` also accept such values when the `Result` was built
where no payload type was known (a call argument, a lambda, a list element).
The `?` operator likewise has
a typed assignment path (`n: int = parseInt(s)?`) and emits the matching Go
type assertion for the unwrapped value. `Result[T, E]` is rejected because errors remain
open `any` values rather than a second type parameter.

`Result.Err(e)` is equally broad: `.error` is also `any`. Use a
structured `Error` when callers need a kind/message/cause contract,
but a string, dict, sentinel object, or raw value is valid when that
fits the domain better.

Reading a member of `Error` on `r.error` (`"failed: " + r.error.kind`,
`f"{r.error.message}"`) views the error as an `Error`, like the `do {}
catch err` binding: an `Error` (or a subclass) as is, any other value as
`Error("", str(v), v)` (empty `kind`, the value's text as `message`, the
value as `cause`). Other members are an unknown-member error; on a
success result `r.error` is `None`, so test `r.ok()` first.

```lammergeier
from lamerrors import Result, Error

func configError(name: str) -> Result {
    return Result.Err({"kind": "MissingConfig", "name": name})
}

func parseError(s: str) -> Result {
    return Result.Err(Error("ParseError", f"bad integer: {s}"))
}

func simpleError() -> Result {
    return Result.Err("permission denied")
}

func main() {
    r: Result = configError("DATABASE_URL")
    if not r.ok() {
        print(r.error)
    }
}
# Output:
# map[kind:MissingConfig name:DATABASE_URL]
```

A payload annotation plus typed assignment gives `unwrap()` the concrete
result type without a raw-Go assertion:

```lammergeier
from lamerrors import Result

func main() {
    r: Result[int] = Result.Ok(42)
    n: int = r.unwrap()
    print(n)
}
```

### The `?` propagation operator

A postfix `?` after a `Result`-typed expression returns early from the
*enclosing function* if the result is an error, otherwise it unwraps
to the value. The two snippets below are equivalent:

```lammergeier fragment
from lamerrors import Result

# With ?
func double(s: str) -> Result[int] {
    n: int = parseInt(s)?
    return Result.Ok(n * 2)
}

# What the compiler desugars it to (sketch)
func doubleDesugared(s: str) -> Result[int] {
    r: Result[int] = parseInt(s)
    if not r.ok() {
        return r
    }
    n: int = r.unwrap()
    return Result.Ok(n * 2)
}
```

The compiler injects the matching type assertion when the receiving
binding is annotated, so `n: int = parseInt(s)?` produces typed Go
without any manual value-casting shim. When the callee declares its
payload (`-> Result[int]`), that type is the `?` value's type everywhere,
so it can be an operand directly: `return Result.Ok(parse(s)? * 2)`,
`f"{word(s)?.toUpper()}"`, `rows()?[0] + 1`, `ratio()? * 4.0 +
parse(s)?` (the int is widened), `[load(r)?.name for r in rows]` (a
`list[str]`). Multiple `?` in one function are fine — each gets its own
internal temporary.

`?` binds to the expression on its left, so the payload can be used
directly: `(m.make()?).key`, `len(words()?)`. A `?` followed by `.` on a
`Result` is propagation then member access (`x()?.y()` means
`(x()?).y()`), so a chain of fallible calls reads left to right:

```lammergeier fragment
func lastStep() -> Result[int] {
    b: Box = load(1)?.next()?.next()?   # each Err returns early
    return Result.Ok(b.v)
}
```

On anything that is not a `Result`, `?.` is a compile error: safe
navigation was removed in 4.12 (``?.` was removed: test `obj != None`
first (`None.field` throws), or use `?` on a `Result```; see
[What can be `None`](#what-can-be-none)). A `?` inside a `try` body or
`catch` handler also propagates to the enclosing function (or `do` block);
a `catch` clause never sees it.

The payload of `?` stays dynamic until `??` tests it: `load()? ?? "none"`
with `load() -> Result[str]` is a `str`, `"none"` when the payload is
`None` (a `Result.Ok(v)` with `v` an `any` holding `None`; a literal
`Result.Ok(None)` for a `Result[str]` is a compile error). Without `??`, a
`None` payload converted to a value type throws `TypeError: None is not a
str`.

`?` only accepts a known `Result` value and only propagates normally from
a function whose return type is bare `Result` or `Result[T]`. A known
`int`, `str`, class, or other non-`Result` operand is a Lam
`error[type]`; unknown and `any` values keep the dynamic escape hatch.
The semantic checker warns when `?` is used outside a `Result`-returning
function or `do/catch` body.

A lambda declared `-> Result` / `-> Result[T]` is such a function: `?` in
its body (block or expression) returns the `Err` from the **lambda**, not
from the function around it, so a callback can use `?` like any helper:

```lammergeier fragment
func apply(fn: func() -> Result[int]) -> Result[int] {
    return fn()
}

func main() {
    r: Result[int] = apply(lambda () -> Result[int] {
        n: int = parseInt("x")?        # Err: the lambda returns it
        return Result.Ok(n)
    })
    print(r.ok())                      # false
    s: Result[int] = apply(lambda () -> Result[int]: Result.Ok(parseInt("2")? + 1))
}
```

As in a function, a `?` inside a `try` body or `catch` handler of such a
lambda returns the `Err` from the lambda (the `catch` clause never sees
it), and a `return` there returns from the lambda; inside a `do` block in
the lambda (also in a `try` within the `do` body) the `do`'s `catch`
receives it. Nested functions behave the same.

A lambda that does not return `Result` has no target for the error: `?`
there panics on `Err` (and is warned about), even inside a
`Result`-returning function.

Because `?` lowers to `Result` helpers, the file must directly import the
helper class with `from lamerrors import Result`; otherwise the compiler
emits a Lam-source `error[import]` before Go runs. A scoped import before
the syntax is valid because imports are compile-time dependencies. A
transitive import from another module does not count, so refactoring that
module cannot silently remove syntax support. `Result as R` remains
unsupported for helper-backed syntax because emitted helpers use the
canonical name.

### The `do { } catch err { }` block

Sometimes you want `?` to short-circuit *locally* rather than back to
the caller. `do/catch` is the structured-error counterpart of `try/catch`:
inside the body, `?` returns from the **block**, and the bound
variable in `catch` receives whatever error was propagated:

```lammergeier fragment
from lamerrors import Result

func main() {
    do {
        a: int = parseInt("1")?
        b: int = parseInt("2")?
        print(a + b)              # 3 — both succeeded
    } catch err {
        print(f"failed: {err}")   # only runs if a ? short-circuited
    }
}
```

The handler only receives the errors `?` propagates. An exception raised
in the body — `raise` / `throw`, a member of `None` (`AttributeError`), a
`None` converted to a value type (`TypeError`), a Go runtime fault — is
not caught by the `do`'s `catch`: the rest of the body is skipped and the
exception goes on to the enclosing `try` / `catch` (or ends the program),
as if the `do` were not there:

```lammergeier fragment
try {
    do {
        n: int = parseInt(text)?          # an Err: handled below
        print(user.name)                  # user is None: an exception
    } catch err {
        print(f"bad number: {err}")       # not for the AttributeError
    }
} catch AttributeError as e {
    print(e)                              # AttributeError: None has no attribute 'name'
}
```

`do/catch` emits a small `Result`-returning helper closure even when the
body does not contain `?`, so it also requires a direct
`from lamerrors import Result` at file or preceding scoped-import level.

Two consecutive `do` blocks are independent; locals declared inside
one block don't leak into the next. The catch variable is mandatory
and lives only inside the handler; write `catch _ { ... }` when the
handler does not use the error (`try { } catch _ { }` and
`catch ValueError as _` likewise bind nothing).

The catch variable is an `Error` (from `lamerrors`): `err.kind`,
`err.message` and `err.cause` work directly, and an `Error` subclass keeps
its class (`match err { case NotFound() as nf { ... } }`). A value that is
not an `Error` (`Result.Err("timeout")`, a number) is wrapped as an `Error`
with an empty `kind`, its text as `message` and the original value as
`cause`; it prints exactly as the value did.

A `return` inside the `do` body (or inside the handler) returns from the
enclosing function, exactly as it would outside the block, and `break` /
`continue` there leave or continue the enclosing loop. When both the body
and the handler end in `return` / `raise`, the `do/catch` block ends the
function (no trailing `return` is needed):

```lammergeier fragment
func parseOr(s: str, fallback: int) -> int {
    do {
        return parseInt(s)?
    } catch _err {
        return fallback
    }
}
```

```lammergeier fragment
from lamerrors import Result

func firstValid(inputs: list[str]) -> int {
    for s in inputs {
        do {
            return parseInt(s)?    # leaves firstValid on success
        } catch err {
            print(f"skipping {s}")
        }
    }
    return -1
}
```

### When to choose what

| Situation                                              | Use                       |
|--------------------------------------------------------|---------------------------|
| Want to jump the stack or there's a handler somewhere above | `raise` / `throw`    |
| Want to manage the problem immiediately or force the caller to check | `Result`    |
| Programmer mistake / impossible state / OS panic       | `raise` / `throw`         |
| Recoverable failure the caller will handle             | return `Result`           |
| Threading several fallible calls together              | `?` in a Result-returning function |
| Containing several fallible calls *without* propagating | `do { ... } catch err { ... }` |

---

## With Statement

Context managers with auto-cleanup:

```lammergeier
from lamos import File

file: File = File.open("file.txt").unwrap()
with file as f {
    data: str = f.read().unwrap()
    print(data)
}
```

`with r as x { ... }` is `try { ... } finally { x.close() }`: the resource's
`close()` method runs when the block ends, before the code after it (once per
iteration in a loop), whichever way the block is left — at its end, by
`return` (the function still returns the value), by `break` / `continue` of
an enclosing loop, by `?` propagation or by an exception (a `catch` around
the `with` sees the resource already closed). Several items open left to
right and close in reverse order; an item without `as` is closed too, and
the `as` name lives in the block:

```lammergeier fragment
func firstLine(path: str) -> str {
    with File.open(path).unwrap() as f {
        return f.readline().unwrap()   # f is closed, then the line returned
    }
}

with Lock("a") as a, Lock("b") as b {
    work(a, b)
}                                      # b.close(), then a.close()
```

A `with` whose block returns or raises on every path ends the function (no
`return` is needed after it). Lam has no `__enter__` / `__exit__`: a
resource is any value with a `close()` method, and an exception is never
swallowed by it.

---

## Del Statement

Delete map entries, list items and list slices:

```lammergeier
scores: dict[str, int] = {"alice": 100, "bob": 95}
del scores["bob"]

xs: list[int] = [0, 1, 2, 3, 4, 5, 6]
del xs[0]          # [1 2 3 4 5 6]
del xs[-1]         # [1 2 3 4 5]
del xs[1:3]        # [1 4 5]
del xs[::2]        # [4]
```

On a list, `del xs[i]` removes the item at `i` (negative counts from the
end) and raises `IndexError` when `i` is out of range; `del xs[a:b]` and
`del xs[a:b:k]` remove a slice with Python's bounds (clamped, negative
from the end; a zero step is a `ValueError`).

---

## Augmented Assignment

The compound-assignment operators rewrite `target op= value` into
`target = target op value` after type-checking the LHS, so they
work on every annotated location an ordinary assignment would.

```lammergeier
n: int = 0
n += 5            # 5
n -= 1            # 4
n *= 3            # 12
n //= 5           # 2  (floor division)
n %= 2            # 0

ratio: float = 9.0
ratio /= 2        # 4.5 (`/=` on an `int` is a type error: use `//=`)

s: str = "ab"
s += "cd"         # "abcd"

flags: int = 0
flags |= 1        # bit set
flags &= ~2       # bit clear
flags ^= 4        # bit toggle
flags <<= 1
flags >>= 1
```

Supported operators: `+= -= *= /= //= %= **= &= |= ^= <<= >>=`.

---

## Assert Statement

`assert <cond>` panics with `"assertion failed"` if the condition
is falsy, and `assert <cond>, <msg>` panics with the supplied
message instead. Useful for invariants and quick test harnesses;
production code should prefer explicit `raise` so the error type
is part of the API:

```lammergeier fragment
func sqrt(n: float) -> float {
    assert n >= 0.0, "sqrt: negative input"
    ...
}
```

Asserts are not stripped from release builds — they execute
unconditionally, like Go's own `panic`. If you need a removable
sanity check, gate it behind a `const debug: bool = ...` flag.

---

## Global Declarations

`global name` declares that an assignment inside a function should
target the module-level binding rather than create a new local.
The keyword serves primarily as a scope-resolution hint for the
semantic checker; the transpiler reaches the existing top-level
variable directly.

```lammergeier
counter: int = 0

func tick() {
    global counter
    counter += 1
}

func main() {
    tick(); tick(); tick()
    print(counter)         # 3
}
```

`nonlocal name` explicitly targets a binding in an enclosing function.
The compiler verifies that the binding exists, rejects ambiguous bindings
redeclared in multiple enclosing functions, and prevents writes to an outer
`const`. Go closures already capture by reference, so valid nonlocal writes
need no runtime wrapper.

---

## Top-Level Statements

Statements may appear at file top level, next to declarations. They run
once, at program start, **before `main()`**, in file order:

```lammergeier
names: list[str] = []

func register(name: str) {
    names.append(name)
}

register("core")              # runs before main()
print(f"{len(names)} plugin")
for extra in ["a", "b"] {
    register(extra)
}
total: int = len(names)       # declared after a statement: sees 3

func main() {
    print(total)              # 3
}
# Output:
# 1 plugin
# 3
```

Rules:

- **Declarations** — `func`, `class`, `interface`, imports, `const`,
  `go!` blocks, annotated globals (`x: T = v`) and the first plain
  assignment of a new name (`count = 0`, an inferred global) — are
  module-level declarations as before. **Everything else** at top level
  (calls, `items.append(3)`, assignments to existing globals, `+=`, field
  and index assignment, `if` / `for` / `while` / `match` / `try` / `do`,
  `raise`, ...) is a top-level statement. A bare string literal (a module
  docstring) is ignored.
- A global declared **before** the file's first top-level statement keeps
  its initializer exactly as today: Go evaluates it during package
  initialization (in dependency order, so `a: int = b + 1` may use a `b`
  declared later), before any top-level statement runs. A global declared
  **after** a top-level statement is zero-valued until its declaration is
  reached: its initializer runs in file order with the statements, so it
  sees their effects. Reading a global in a top-level statement *before*
  its declaration is a compile error.
- Names first assigned inside a top-level block (`if c { mode = "a" }`,
  match cases, loop and `try` bodies, `x, y = 1, 2`) are module globals,
  visible to every function. Loop targets (`for i in ...`) stay local to
  the loop.
- **Imported modules** run their top-level statements when the module is
  initialized: modules initialize in dependency order — a module's imports
  (transitively, following imports in source order) before the module —
  each module exactly once, the main file last, all before `main()`.
- An exception raised by a top-level statement (and not caught there)
  aborts the program before `main()` starts. `return`, `break` and
  `continue` are not valid at top level.

---

## Nested Functions

A `func` may be declared inside another `func` body. Lam compiles
the inner declaration to a Go closure assigned to a local variable
of the inner function's name, so the inner function can read and
mutate the surrounding locals exactly like a `lambda`. Inside a class
method or constructor a nested `func` is such a closure too (not a method):
it uses the method's `self` without declaring it.

The two forms — nested `func` and `lambda` — compile to the same
Go closure. Capturing an active `for` target emits `warning[capture]` because
all closures may observe the loop variable's later value; copy it into a
per-iteration local when each closure needs a snapshot. Parameters that shadow
the loop target do not warn. The forms otherwise differ only in what the reader
sees:

- A **nested `func`** has a name. The name shows up in IDE
  outlines, `grep`, stack traces from a `throw` inside the
  helper, and code review — so it's easier to answer *"what does
  this helper do?"* at a glance. The full `func` shape also lets
  you attach typed parameters, a return type, and a docstring:

  ```lammergeier fragment
  func settle(orders: list[Order]) -> int {
      # The helper gets a name (``total``) and an explicit
      # signature, so a reader scanning the outer function sees
      # both the call site and the definition without leaving
      # the scope.
      func total(subset: list[Order]) -> int {
          sum: int = 0
          for o in subset { sum += o.amount }
          return sum
      }
      pending: list[Order] = orders.filter(lambda o: not o.paid)
      return total(pending)
  }
  ```

- A **`lambda`** is anonymous and expression-shaped. Reach for it
  when the closure is a one-off passed directly into another
  call — naming it would only add noise:

  ```lammergeier fragment
  # The lambda is never referred to again; inlining it keeps
  # the reader's eyes on the data flow, not on a helper name.
  doubled: list[int] = nums.map(lambda x: x * 2)
  ```

Rule of thumb: if the helper gets referenced more than once, or
needs a type signature or docstring, write it as a nested `func`;
otherwise use `lambda`.

```lammergeier fragment
func adder(base: int) -> int {
    func add(x: int) -> int {
        return base + x        # closes over `base`
    }
    return add(5)
}

func tracePlugin(srv: Server) {
    func start(req: Request, res: Response) {
        req.ctx["traceId"] = randomTraceId()
    }
    func finish(req: Request, res: Response) {
        res.setHeader("X-Trace-Id", str(req.ctx["traceId"]))
    }
    srv.onRequest(start)
    srv.onResponse(finish)
}
```

A nested `func` is only visible inside the enclosing body; it is
not callable from anywhere else. To expose a helper widely, lift
it to module scope. Nested funcs may carry their own generic type
parameters (see "Functions, Defaults, Lambdas, and Nested Helpers")
and can be declared inside `if` / `else` blocks too. A call binds them from
its arguments like a call of a top-level generic function: with `func
pick[T](xs: list[T], i: int) -> T` nested in `main`, `pick(["a"], 0)` passes
a `list[str]` and returns a `str` (list, dict and set literals, lambdas and
class instances type `T`; `pick[str](...)` spells it explicitly).

Parameters of a nested `func` take defaults and keyword arguments like
those of a top-level function, and calls are checked against them
(missing, unknown or extra arguments are Lam errors). A default is
evaluated at each call that leaves the argument out and may read the
enclosing function's locals and parameters. A nested `func` may call
itself recursively:

```lammergeier
func report(n: int) -> str {
    func pad(s: str, width: int = 5, fill: str = ".") -> str {
        return fill * (width - len(s)) + s
    }
    func fact(k: int, acc: int = 1) -> int {
        return acc if k <= 1 else fact(k - 1, acc * k)
    }
    return pad(str(n)) + pad(str(fact(n)), fill="0")    # ....300006
}
```

---

## Strings are sequences of characters

A `str` is Unicode text (stored as UTF-8). Like Python 3, indexing, slicing
and `len` count **characters** (code points), never bytes: `s[i]` is a
one-character `str`, `len(s)` is the number of characters, and a slice cuts
between characters, so it never splits one. Loops (`for c in s`,
`enumerate(s)`), `reversed(s)`, `sorted(s)` and comprehensions give the same
characters. Binary data is `bytes`, which indexes and measures bytes
([Bytes](#bytes)).

```lammergeier
s: str = "naïve 日本"
print(len(s), s[2], s[-1], s[2:5], s[::-1])
first: str = s[0]                 # a one-character str
print(first.toUpper() + s[1:], s[2] == "ï")
print(ord(s[2]), chr(26085), len(bytes(s)))
# Output:
# 8 ï 本 ïve 本日 evïan
# Naïve 日本 true
# 239 日 13
```

- `ord(c)` is the code point (`int`) of a one-character `str` (a
  `TypeError` for another length) and `chr(n)` the one-character `str` of a
  code point (a `ValueError` outside 0..0x10FFFF). `int(c)` of a character
  parses it as a number, like Python (`int("7")` is 7).
- An index out of range raises `IndexError` with character positions
  (`index out of range [3] with length 3`); slices clamp, as for lists. A
  constant index outside a string literal is a compile error (`"é"[1]`).
- The positions of `index` / `lastIndex` and the widths of `center`,
  `zfill`, `padLeft`, `padRight` and of f-string specs (`{s:>10}`,
  `{s:.3}`) count characters too, so `s[s.index(sub):]` starts at `sub`.
- `in`, comparisons (code point order), `+`, `*` and the other string
  methods work on whole strings and are unaffected.
- `bytes(s)` is the UTF-8 encoding (one item per byte) and `str(data)` the
  text of UTF-8 bytes. The size in bytes of a `str` (a `Content-Length`, a
  byte limit) is `len(bytes(s))`, computed without copying the string. A `str` holding invalid UTF-8 (from such bytes)
  counts each invalid byte as one character.

**Performance.** ASCII text takes a fast path (its bytes are its
characters). On other text, `s[i]` and slices walk the characters of a short
string; a long one (more than 64 bytes) gets a character index the first
time it is indexed, kept for a few recently used strings (it holds them in
memory until replaced), so that a scanner loop (`while i < len(s) { c = s[i]
... }`) stays linear. Iterating with
`for c in s` or `enumerate(s)` is still the fastest way through a string.

---

## Slicing

Lam supports the full Python slicing surface — negative indices,
omitted bounds, and an optional stride — for both lists and
strings:

```lammergeier
xs: list[int] = [10, 20, 30, 40, 50]

# Plain bounds
print(xs[1:3])     # [20 30]
print(xs[:3])      # [10 20 30]
print(xs[2:])      # [30 40 50]
print(xs[:])       # full copy

# Negative indices count from the end
print(xs[-2:])     # [40 50]
print(xs[:-1])     # [10 20 30 40]
print(xs[-3:-1])   # [30 40]

# Stride (positive or negative)
print(xs[::2])     # [10 30 50]
print(xs[1::2])    # [20 40]
print(xs[::-1])    # [50 40 30 20 10]

# Strings work the same way and the result is still a string.
s: str = "hello world"
print(s[6:])       # world
print(s[-5:])      # world
print(s[::-1])     # dlrow olleh
# Output:
# [20 30]
# [10 20 30]
# [30 40 50]
# [10 20 30 40 50]
# [40 50]
# [10 20 30 40]
# [30 40]
# [10 30 50]
# [20 40]
# [50 40 30 20 10]
# world
# world
# dlrow olleh
```

A negative index counts from the end like Python, whether it is a constant
(`xs[-1]`, `s[-2]`) or computed at runtime (`xs[i]` with `i = -1` is the
last element), on lists, strings and tuples, for reads and for assignment
targets (`xs[i] = 0`, `xs[i] += 1`, `grid[r][c] = v`). An index still out
of range, from either end, raises `IndexError` (catchable with
`catch IndexError` or `catch LookupError`). Dictionaries use the key as
given (`d[-1]` is the entry with key `-1`).

```lammergeier
func at(xs: list[int], i: int) -> int {
    return xs[i]
}

print(at([10, 20, 30], -1))   # 30
print(at([10, 20, 30], -3))   # 10
at([10, 20, 30], -4)          # IndexError
```

The adjustment is a couple of integer instructions; it is skipped when the
index is provably non-negative: non-negative constants, `len(...)`,
`xs[len(xs) - 1]`, the variable of `for i in range(n)` / `range(a, b)` with
`a` non-negative / `range(a, b, -1)` down to `-1` or a non-negative bound,
the index of `for i, x in enumerate(xs)`, a local whose every assignment
in the function keeps it non-negative (`i = 0` ... `i += 1`,
`mid = len(xs) // 2`), `+`, `*`, `//`, `min` / `max` / `abs` of such
values, `i % n` with a non-negative `n` (whatever `i`: `%` takes the sign of
the divisor), and `i - k` when `i` is known to be at least `k`
(`for i in range(1, len(xs)) { xs[i - 1] }`).

Indexing a string with a single integer gives the one-character `str` at
that character position ([Strings are sequences of
characters](#strings-are-sequences-of-characters)), so string methods,
comparisons and `+` apply to it directly; `ord(s[i])` is its code point.
`string(s[i])`, the conversion older programs used when indexing gave a
byte, is still accepted (a no-op).

```lammergeier
w: str = "hello"
print(w[0].toUpper() + w[1:])   # Hello
print(w[0] == "h", ord(w[-1]))  # true 111
```

The cheap `[a:b]` form of a list (with non-negative bounds and no step)
is lowered to Go's native slice syntax; other list slices to a small
typed function keeping the list's type. Strings are sliced by character
by runtime helpers (docs/TRANSPILATION.md).

### Slices share the list's storage

Unlike Python, a list slice keeps Go semantics: `xs[a:b]`, `xs[a:]` and
`xs[:b]` (no step, no negative literal bound; the bounds may be any `int`
expressions) are views of the list's storage, not copies. A write through the
slice or the list is seen by the other, and appending to a shorter slice of
the list overwrites the items past its end:

```lammergeier
xs: list[int] = [0, 1, 2, 3, 4, 5]
tail: list[int] = xs[3:]
xs = xs[:3]
xs.append(99)       # writes where xs[3] was
print(tail[0])      # 99
print(tail)         # [99 4 5]
```

Copy a slice that must outlive later writes or appends: `xs[:]` is an
independent copy (`xs[3:][:]` copies the tail), and so is a comprehension
(`[x for x in xs[3:]]`). A slice with a step or a negative literal bound
(`xs[::2]`, `xs[-2:]`) builds a new list today, but write the copy explicitly
rather than rely on that. Strings are immutable, so their slices never share
anything observable.

## Slice Assignment

Replace a slice of a list with new values:

```lammergeier
a: list[int] = [1, 2, 3, 4, 5]
a[1:3] = [10, 20]
# a is now [1, 10, 20, 4, 5]

b: list[int] = [1, 2, 3, 4, 5]
b[2:5] = [3]
# b is now [1, 2, 3]
```

Slice assignment uses the cheap (non-negative, no-step) form; for
Python-style negative-index removal, build the new slice
explicitly with the read-side `[a:b]` and assign it back.
When the list target has a known element type, anonymous replacement
literals are lowered to that type recursively, so nested replacements such as
`rows[0:1] = [[6, 8]]` preserve `list[list[int]]` instead of falling back to
`list[any]`.

---

## Generators / Yield

Generator functions using `yield` (compiled to a generator handle on the
function body, see [TRANSPILATION.md](#/docs/transpilation?h=generators)):

```lammergeier
func fibonacci(n: int) -> int {
    a: int = 0
    b: int = 1
    for i in range(n) {
        yield a
        a, b = b, a + b
    }
}

func main() {
    for val in fibonacci(10) {
        print(val)
    }
}
# Output:
# 0
# 1
# 1
# 2
# 3
# 5
# 8
# 13
# 21
# 34
```

Generators may also be generic static methods, including methods imported from
another module. The compiler infers concrete element types for inline list
literals and ranges directly over the returned generator:

```lammergeier
from lamsort import Sort

for value in Sort.iterSorted([3, 1, 2]) {
    print(value)
}
```

`Sort.iterSorted` uses natural ordering; `Sort.iterSortedWith` accepts a typed
three-way comparator for arbitrary classes. Both copy the input and select each
next value incrementally.

The declared return type of a generator is the type of the values it yields
(`-> generator[T]` is accepted too, and `iterator[T]` is another name of
`generator[T]`), and the loop variable (or comprehension
target) has that type: `for batch in Csv.batches(path)` gives a
`Result[list[list[str]]]`, so `rows: list[list[str]] = batch?` or
`batch.unwrap()[0]` are typed, for stdlib, local and imported generators.
Each `yield` must give a value of that type (`yield "x"` in a
`-> generator[int]` is a Lam error). Functions, static methods, instance
methods (`self` is the receiver) and functions nested in another function
can be generators, and a bare `return` ends one:

```lammergeier
class Shelf {
    func init(self, names: list[str]) { self.names: list[str] = names }

    func labels(self, limit: int) -> str {
        if limit <= 0 {
            return
        }
        for n in self.names[:limit] {
            yield n.toUpper()
        }
    }
}

for label in Shelf(["a", "b"]).labels(1) {
    print(label.toLower())    # a
}
```

`generator[T]` is also a type for parameters, variables and fields holding
a generator (a value read once, element by element), with any element type
(a class, a generic class, a list, a dict, a tuple):

```lammergeier fragment
func circles() -> generator[Circle] {
    yield Circle("north", 1)
}

func titles(g: generator[Circle]) -> list[str] {
    return [c.title for c in g]
}

print(titles(circles()))      # [north]
```

Generators follow Python's semantics:

- **Lazy.** Calling a generator runs nothing; the body runs up to its next
  `yield` each time a value is asked for, in step with the consumer (it
  never runs ahead), and a generator that is never iterated costs nothing.
- **Ending early ends the generator.** A loop (or comprehension) over a
  generator call — `for x in gen()` — owns the generator: when the loop is
  left before the generator is exhausted, by `break`, `return`, `?`
  propagation or an exception of the loop body, the generator ends at the
  `yield` it is suspended at, running its `finally` blocks and closing its
  `with` resources (Python's `GeneratorExit`), before the code after the
  loop. The exception of a loop body never reaches a `catch` of the
  generator around its `yield`.
- **A generator value is resumable.** A generator kept in a variable, a
  field or a parameter (`g: generator[int] = count(5)`) is iterated where
  the previous loop stopped: `for x in g { break }` leaves it suspended, and
  the next `for x in g` continues with the next value. Such a generator,
  dropped before it is exhausted, is ended (its pending `finally` blocks
  run and its `with` resources close) when the garbage collector reclaims
  it — also when it is part of a cycle, such as an object keeping a
  generator of its own method in a field (`self.items = self.produce()`):
  a suspended generator is plain data (its body is compiled to a state
  machine), so dropping the object reclaims both (see below for a
  `finally` using `self`).
- **Every construct can suspend.** A `yield` may sit in any statement of
  the body — nested loops (`break`, `continue`, loop `else`), `if` /
  `elif`, `match`, `try` / `catch` / `else` / `finally`, `with`, `do` /
  `catch` — and the body continues from it. An exception raised after a
  resume is caught by the generator's own `catch` around it.
- **Exceptions reach the consumer.** An exception raised in a generator
  body is raised where the next value was asked for: a `try` around the
  loop catches it.
- **Concurrent consumers** (async tasks or Go goroutines sharing one
  generator value) each receive different values; the body runs for one of
  them at a time.
- **`close()` ends a generator**, like Python's `generator.close()`:
  `g.close()` on any generator value (a variable, a field, a parameter, an
  `iterator[T]`, a call result) runs the pending `finally` blocks and `with`
  closes of the `yield` it is suspended at (Python's `GeneratorExit`), and
  the generator yields nothing more. An exception raised there reaches the
  caller of `close()`. Closing a generator that is exhausted, never started
  or already closed does nothing; a generator closed by `close()` is not
  closed again when it is collected. `close()` called while the body is
  computing a value — by the body itself (a `finally` calling the object's
  own `close()`, which closes the generator) or by another task — does not
  wait for it: the generator ends as soon as that value is produced. Called
  from the `finally` that `close()` is running, it does nothing.

```lammergeier
class Feed {
    func init(self, path: str) {
        self.path: str = path
        self.lines: generator[str] = self.read()
    }

    func read(self) -> generator[str] {
        try {
            yield "first line of " + self.path
            yield "second line of " + self.path
        } finally {
            print("closed " + self.path)
        }
    }

    func close(self) {
        self.lines.close()
    }
}

feed: Feed = Feed("a.txt")
for line in feed.lines {
    print(line)               # first line of a.txt
    break
}
feed.close()                  # closed a.txt
# Output:
# first line of a.txt
# closed a.txt
```

A dropped generator's `finally` blocks run with what they use. A method
generator stored in a field of its own object whose `finally` uses `self`
(`self.lines = self.read()` above, or `o.lines = o.read()`) forms a cycle
with that object: Go collects the two together when the object is dropped
before the generator ends, and the `finally` cannot run any more — the
object it needs is gone. The program then prints one line on stderr,
`Exception ignored in generator Feed.read: its finally uses the object
holding it, collected with it, so it did not run; call close() before
dropping the object`. Close such a generator (or exhaust it) before
dropping its object, as `Feed.close` does; the compiler warns at the
assignment when no method of the class closes that field ("generator
`Feed.read` is stored in its own object and its `finally` uses `self`: ...
call `self.lines.close()` before dropping the object (for example in the
object's own `close()`)"). A generator
collected while its object is still alive — the field reassigned
(`self.lines = self.read()` again), or stored somewhere else — runs its
`finally` normally. A generator taken out of its object (`it = feed.lines`)
keeps the object usable while it is iterated after the object is dropped;
dropping it then collects both (and reports the `finally`), unless the
field no longer holds it. Other values a `finally` uses that reference the
object (a local `me = self` read in the `finally`, a `with` resource
holding `self`) keep it reachable: neither is ever collected (the compiler
warns for a `with` using `self`).

A body using `defer`, a `yield` as a
value (`more = yield v`) or a `?` inside a `try` / `with` / `do` nested in a
`do` block holding a `yield` is not compiled to a state machine: a
suspended generator of that kind is held by a goroutine, so one dropped
while an object it uses holds it is never collected (the compiler warns:
"generator `name` uses `defer`, so it runs on a coroutine while
suspended"); `close()` it, or exhaust it, before dropping it.

`yield from src` yields every value of `src` in turn (another generator, a
list, any iterable), like `for v in src { yield v }`; ending the outer
generator ends a generator call it is delegating to:

```lammergeier fragment
func both() -> generator[int] {
    yield from count(2)       # 0 1
    yield from [7, 8]         # 7 8
}
```

```lammergeier fragment
func lines(path: str) -> generator[str] {
    f: File = File.open(path).unwrap()
    try {
        for line in f.readlines().unwrap() {
            yield line
        }
    } finally {
        f.close()             # also when the consumer stops early
    }
}

for line in lines("big.txt") {
    if line == "" {
        break                 # the file is closed here
    }
}
```

---

## Functional Programming

Lists support `.map()`, `.filter()`, `.reduce()`, `.any()`, `.all()`, and `.foreach()`.

**All of these are eager.** Each call produces a fresh `[]T` slice
(or, for `.reduce` / `.any` / `.all` / `.foreach`, a scalar)
immediately — the callback runs once per element as part of the
method's own IIFE. `.any` / `.all` additionally short-circuit on
the first definitive result.

If you want pipeline-style laziness — one element flowing through
the chain at a time, `take` / `takeWhile` bailing out before the
rest of the input is touched — reach for the
[`lamiter` stdlib module](#/docs/stdlib?h=lamiter--itert) (`Iter.fromList(xs)
.map(f).filter(g).take(10).toList()`). That's the only place in
the language where the combinator chain is deferred to the
terminal call.

```lammergeier
func double(x: int) -> int {
    return x * 2
}

func is_even(x: int) -> bool {
    return x % 2 == 0
}

func add(a: int, b: int) -> int {
    return a + b
}

func main() {
    nums: list[int] = [1, 2, 3, 4, 5]

    mapped: list[int] = nums.map(double)       # [2 4 6 8 10]
    filtered: list[int] = nums.filter(is_even) # [2 4]
    total: int = nums.reduce(add)              # 15
    total2: int = nums.reduce(add, 10)         # 25 (with initial value)

    has_even: bool = nums.any(is_even)         # true
    all_even: bool = nums.all(is_even)         # false
}
```

These methods also work with lambdas. Two forms are supported:

**Inferred params** — written with bare names; the compiler propagates
the receiver's element type into each lambda parameter (and infers the
return type for predicates and arithmetic bodies):

```lammergeier fragment
doubled: list[int] = nums.map(lambda x: x * 2)
evens: list[int]  = nums.filter(lambda x: x % 2 == 0)
total: int        = nums.reduce(lambda a, b: a + b, 0)
```

**Annotated params** — wrap the whole parameter list in one paren
group; type annotations are optional per-param. Use this form for
stand-alone lambdas or when the caller context can't supply a hint:

```lammergeier fragment
doubler = lambda (x: int): x * 2
adder   = lambda (a: int, b: int): a + b
result: list[int] = nums.map(doubler)
```

Function references work the same way, builtins included:
`words.map(len)` is a `list[int]`, `nums.map(str)` a `list[str]`. A
`map` changes the element type for the rest of a chain
(`words.map(lambda w: len(w)).filter(lambda n: n > 1)` filters ints),
`reduce(fn, initial)` accumulates in the initial value's type
(`words.reduce(lambda acc, w: acc + len(w), 0)` is an `int`), and a
predicate (`filter` / `any` / `all`) whose body is not a `bool`, or a
lambda with the wrong number of parameters, is a compile error.

**Explicit return type** — append `-> Type` between the params and
the body when inference can't reach it (typically multi-line bodies
or generic combinators):

```lammergeier
toFloat = lambda (x: int) -> float: float(x)
```

**Multi-line body** — replace the `:` body separator with a
brace-delimited suite. Multi-line lambdas need an explicit
`return` to yield a value; without one, the lambda's return type
stays `any` and callers receive a zero value:

```lammergeier
classify = lambda (n: int) -> str {
    if n < 0 {
        return "negative"
    }
    if n == 0 {
        return "zero"
    }
    return "positive"
}
print(classify(-3))   # "negative"
```

The inline (untyped) form does not accept the brace syntax — use
the paren-typed form when you want a multi-line body.

**Contextual typing** — a lambda written where a `func(...)` value is
expected (a parameter, an annotated variable, a `return` from a function
returning a `func` type, a `func`-typed field) takes its parameter and
return types from that type, so bare parameter names are enough:

```lammergeier fragment
func apply(f: func(int) -> bool, x: int) -> bool { return f(x) }
func run(f: func()) { f() }
func maker() -> func() -> Shape { return lambda: Square(1) }

ok: bool = apply(lambda x: x > 0, 3)   # x: int, returns bool
check: func(int) -> bool = lambda a: a > 1
run(lambda: print("tick"))             # void body for func()
```

A lambda whose body is a call that produces no value (`print(...)`, a
function without a return type) is a void `func` even where the expected
type is `any` (`Cron.schedule(expr, lambda: print("tick"))`). Where a void
function is expected, a `None` body is a no-op callback (`quiet: func(str) =
lambda _text: None`).

---

## Multiple Return Values

Functions can return multiple values:

```lammergeier
func swap(a: int, b: int) -> (int, int) {
    return b, a
}

func main() {
    x, y = swap(1, 2)
    print(x)  # 2
    print(y)  # 1
}
```

---

## What can be `None`

Lam has no optional type and no safe navigation (`optional[T]`,
`Option[T]` and `obj?.member` were removed in 4.12). Whether a value can
be `None` depends on its type:

| Can be `None` | Never `None` |
|---|---|
| class references (also generic classes: `Box[int]`), interface values, `html`, `xml`, `json` (null), `any`, `Result` payloads (dynamic, see `?` below) | the value types `str`, `int`, `float`, `bool`, `bytes`, lists, dicts, sets, tuples |

A reference holds `None` when it is assigned, passed, returned or stored
as `None` (`func find(id: int) -> User { ... return None }`, `h: html =
None`, `Result.Ok(None)` in a `Result[User]`). A literal `None` where a
value type is expected is a compile error (``cannot assign `None` to `str`
variable `s` (a `str` cannot be `None`: use a default value, a `Result`,
or `any`)``), also through a ternary branch (`s: str = "a" if c else None`)
and in `Result.Ok(None)` for a `Result[str]`. A `None` that reaches a value
type at run time — an `any`, the payload of a `Result` built from an `any`,
a `dict[str, any]` lookup, a JSON null, `return None` in a `-> T` of
generic code with `T = int` — throws a catchable `TypeError: None is not a
str` (`an int`, `a list[int]`...) where it is converted.

`print`, `str()` and f-strings show a `None` as `None`, also inside lists
and dicts (`[1 None]`, `map[k:None]`), and so do SQL NULLs read as `any`
and missing cache entries.

**Checking for `None` is the program's duty.** A member of `None` throws
`AttributeError: None has no attribute 'name'`: a field read or write, a
method call (also of a method that never uses `self`), an interface method.
Test the reference first (`if u != None`, `if u == None { return }`, `u !=
None and u.ok`, `u.name if u != None else "-"`); a narrowed local is used
without the run-time check. It is an exception like any other: `try` /
`catch AttributeError` (or `TypeError`, or a catch-all) catches it, and it
goes on through a `do` / `catch`, whose handler only receives the errors
`?` propagates from a `Result` (see
[The `do { } catch err { }` block](#the-do---catch-err---block)):

```lammergeier
from lamerrors import Result

class User {
    name: str = ""
}

func find(name: str) -> User {
    if name == "ada" {
        u: User = User()
        u.name = "ada"
        return u
    }
    return None                         # a class reference can be None
}

func main() {
    u: User = find("bob")
    if u != None {
        print(u.name)                   # not reached
    }
    try {
        print(u.name)
    } catch AttributeError as e {
        print(e)                        # AttributeError: None has no attribute 'name'
    }
    try {
        do {
            print(find("eve").name)     # an exception: not for the do's catch
        } catch err {
            print(f"do: {err}")         # not reached
        }
    } catch AttributeError as e {
        print(f"try: {e}")              # try: AttributeError: None has no attribute 'name'
    }
}
# Output:
# AttributeError: None has no attribute 'name'
# try: AttributeError: None has no attribute 'name'
```

An uncaught `None` error ends the program like any uncaught exception
(exit status 2, `panic: AttributeError: None has no attribute 'name'` and
the Lam line on stderr), also inside a `do` body.

### Null coalescing `??`

`a ?? b` is `a` unless it is `None`, otherwise `b`; chains fold from the
right (`a ?? b ?? c` is `a ?? (b ?? c)`) and stop at the first value that
is not `None`. It is meaningful for what can be `None`:

- a class reference or an interface value: `(lookup(id) ?? guest).name`,
  typed as the reference (a subclass fallback is fine: `lookup() ??
  Admin("root")` is a `User`);
- `html` / `xml`: `page() ?? <><p>empty</p></>`;
- `any`: `row["note"] ?? ""` (an `any`; annotate the target, `note: str =
  row["note"] ?? ""`, to convert);
- a `Result` payload through `?`: the payload stays dynamic until `??`
  tests it, so `load()? ?? "none"` with `load() -> Result[str]` is a `str`
  (an `Err` still propagates; an `int` payload with a `float` fallback is
  a `float`);
- a dict lookup: `d[key] ?? fallback` selects the fallback when the key is
  missing and has the value type;
- `json`: `doc.key ?? "x"` is a `json` (an annotated target extracts its
  type: `name: str = doc.name ?? "anon"`).

On a value type, which is never `None`, `??` has no effect and is a
warning (``warning[type]: `name` is a `str`, never `None`: `?? "anon"` has
no effect``). `x ?? None` is `x`.

Three cases of `Foo()? ?? "none"` with `Foo() -> Result[str]`: a payload,
a `None` payload, an error:

```lammergeier
from lamerrors import Result

func lower(s: str) -> str {
    return s.toLower()
}

# 1. A payload: `??` keeps it.
func Foo() -> Result[str] {
    return Result.Ok("Hello")
}

func example1() -> Result[str] {
    x = Foo()? ?? "none"
    return Result.Ok(x)                 # Hello
}

# 2. A `None` payload (built from an `any`): `??` gives the fallback, no
#    exception; converted to a `str`, it throws `TypeError`.
func FooNone() -> Result[str] {
    nothing: any = None
    return Result.Ok(nothing)
}

func example2() -> Result[str] {
    print(FooNone()? ?? "none")         # none
    try {
        print(lower(FooNone()?))        # not reached
    } catch TypeError as e {
        print(e)                        # TypeError: None is not a str
    }
    return Result.Ok("done")
}

# 3. An error: `?` jumps to the `do` / `catch` handler.
func FooErr() -> Result[str] {
    return Result.Err("nope")
}

func main() {
    print(example1().unwrap())          # Hello
    _ = example2()
    do {
        print(FooErr()? ?? "none")      # not reached
    } catch err {
        print(f"caught: {err}")         # caught: nope
    }
}
# Output:
# Hello
# none
# TypeError: None is not a str
# caught: nope
```

**`?` is for errors, `try` for exceptions.** `expr?` on a `Result` gives
the payload, or returns the error from the enclosing `Result` function
(jumps to the `do` / `catch` handler; raises where there is no `Result` to
return). A `None` error (`AttributeError`, `TypeError`) is an exception:
`try` / `catch` handles it, a `do` / `catch` does not. A `?`
followed by `.` on a `Result` is propagation then a member access
(`load()?.name` is `(load()?).name`). On anything else `?.` is a compile
error: ``?.` was removed: test `obj != None` first (`None.field` throws),
or use `?` on a `Result```.

**Migrating from 4.11 and earlier.** `optional[Shop]` (also `Option[Shop]`,
`Result[optional[html]]`, `list[optional[Shop]]`) is a compile error
pointing to `Shop`: write the reference type itself. `optional[str]` (a
value payload) is an error pointing to a `Result[str]` (an error when there
is no value), a default value or `any`; a markup attribute written
`role: optional[str] = "alert" if failed else None` becomes `role =
"alert" if failed else None` (an `any`; a `None` attribute value still
omits the attribute). `obj?.field` becomes a `None` test (`obj.field if
obj != None else d`).

---

## Dictionary Destructuring

JS-style `{key1, key2, key3} = mapping` pulls one or more keys out
of a dict-shaped value into local variables in a single statement.
A `{key: localName}` form lets you rename on the fly:

```lammergeier
user = {"name": "alice", "age": 30, "role": "admin"}

# Bind ``name`` and ``age`` directly.
{name, age} = user
print(name)      # alice
print(age)       # 30

# Rename: bind ``user["role"]`` to a different local.
{role: userRole} = user
print(userRole)  # admin

# Mix and match — the order doesn't matter.
{age: aliceAge, name: aliceName, role} = user
```

The right-hand side may be any expression that evaluates to a
dict; it is evaluated **once** into a synthetic temporary, so
`{a, b} = computeUser()` only calls `computeUser` once. The
introduced names are plain locals — annotate them on a follow-up
line if you need a specific Lam type:

```lammergeier fragment
{name, age} = user
n: str = name        # tighten the inferred ``any`` type
a: int = age
```

Defaults use `key = expression`, and combine with aliases as
`key: localName = expression`:

```lammergeier fragment
{name, role = "reader", age: years = 0} = payload
```

The destructuring rewrite happens at the preprocessor layer, so the pattern
must sit at statement start. When the right side is a dictionary literal, a
missing key without a default is a shared compiler/LSP `error[assign]`.
Dynamic dictionaries retain runtime lookup semantics because their keys are
not statically knowable.

Tuple/list assignment destructuring (`a, b = pair()` or `a, b = [1, 2]`)
uses selected overload signatures, imported and Go-backed Lam wrapper
annotations, and literal element types to report arity/type errors. New targets
emit Go `:=`; reassignments emit `=`; list/tuple literals are expanded into
individual right-hand values.

Every unpacked name takes the declared element type of the tuple, whatever
holds it: a function or method result (also inherited, imported, static and
generic ones whose type arguments are known), a tuple local or field, a
`Result[tuple[...]]` payload through `?`, or the annotation of
`a, b: tuple[float, str] = ...`. `_` skips a position, and `a, b = b, a`
swaps existing locals:

```lammergeier
func spans() -> tuple[list[int], str] {
    return ([1, 2, 3], "ms")
}

func main() {
    values, unit = spans()
    values.append(4)                # `values` is a `list[int]`
    print(len(values), unit.toUpper())
    first, second = 1, 2
    first, second = second, first
    print(first, second)
}
# Output:
# 4 MS
# 2 1
```

Targets do not nest: `a, (b, c) = row` is an error (`nested tuple targets
are not supported`); unpack the inner tuple in a second assignment.

---

## Tuple Destructuring in Parameters

A function parameter can be a parenthesised list of names paired with a
`tuple[...]` annotation. The compiler emits a single synthetic slice
argument and binds the inner names (with typed assertions) at the top
of the body:

```lammergeier
func midpoint((x, y): tuple[int, int]) -> int {
    return (x + y) // 2
}

func greet((first, last): tuple[str, str]) -> str {
    return f"Hello, {first} {last}"
}

func main() {
    print(midpoint((4, 10)))          # 7
    print(greet(("Ada", "Lovelace"))) # Hello, Ada Lovelace
}
# Output:
# 7
# Hello, Ada Lovelace
```

At the call site the tuple literal `(x, y)` is wrapped as a Go
`[]interface{}{x, y}` so it travels as one value.

---

## Generics / Type Parameters

Both functions and classes accept an optional type-parameter list
immediately after their name. The grammar is `[T, U: constraint, ...]`;
an omitted constraint defaults to Go's `any`.

```lammergeier
func identity[T](x: T) -> T {
    return x
}

func pair_first[T, U](a: T, b: U) -> T {
    return a
}

func max_of[T: ordered](a: T, b: T) -> T {
    if a > b { return a }
    return b
}
```

`max(a, b)` / `min(a, b)` (any number of operands) of values of an
`ordered` (or `number`) type parameter compare them as that type, strings
included: `func clamp[T: ordered](v: T, lo: T, hi: T) -> T { return
min(max(v, lo), hi) }`.

Type arguments may be explicit (`identity[int](1)`) or inferred from bound
arguments (`identity(1)`). Inference unifies repeated parameters recursively,
so `same[T](left: T, right: T)` rejects `same(1, "two")`, and
`sameList[T](list[T], list[T])` rejects mixed element types. The inferred
mapping also specializes return types, constructors, imported generic
functions/classes, and member inference. A function passed by name binds
the type parameters of a callback parameter (`mapList(names, len2)` with
`f: func(T) -> U` and `len2: func(str) -> int` gives `list[int]`), and a
`.map(lambda p: p.name)` over a `list[Person]` types `p` as `Person`. If an
argument is `any` or otherwise unknown, the checker keeps the conservative
fallback instead of guessing.

The annotations of a lambda argument bind type parameters too, also inside
`Result[T]`, `list[T]` and `dict[K, V]`:
`inTx(conn, lambda (tx: Conn) -> Result[int]: count(tx))` with `func
inTx[T](conn: Conn, fn: func(Conn) -> Result[T]) -> Result[T]` gives
`T = int` (as does `inTx(conn, count)` with `count(c: Conn) ->
Result[int]`). A type parameter that only appears in the result is bound by
the type the call's value must have where it is written, with `func
make[T]() -> Result[T]`:

```lammergeier fragment
r: Result[int] = make()          # the annotated variable it initializes
n: int = make()?                 # through `?`: a `Result[int]` is expected

func load() -> Result[int] {
    return make()                # the declared result of the function
}

take(make())                     # the parameter: func take(r: Result[int])
take(r=make())                   # keyword arguments, methods, constructors
self.items = none()              # the field: self.items: list[int]
f = lambda () -> Result[int]: make()   # a lambda's declared result

rs: list[Result[int]] = [make()]       # an item of a typed collection literal
m: dict[str, Result[int]] = {"a": make()}   # (list / set elements, dict values,
rs.append(make())                       #  nested literals too), `append` /
rs.insert(0, make())                    #  `insert` / `extend` / set `add`
m["b"] = make()                         #  arguments and `d[k] = ...`
```

A generic constructor whose type parameter only an empty literal (or no
argument) mentions takes the type arguments of the same expected types, and
the literal gets the element type: `c: Box[int] = Box([])`, `return
Box([])` in a `-> Box[int]` function, `take(Box([]))`, `d: Bag[str] =
Bag({})`, `r: Registry[str, int] = Registry()`, `xs: list[Box[int]] =
[Box([])]`, `xs.append(Box([]))`. A parameter type that
mentions the callee's own type parameters (`check[U](r: Result[U])`), `any`
and a result of another shape give none. An explicit instantiation keeps
its type arguments in an unannotated local: `b = Box[int](5)` is a
`Box[int]`.

When nothing gives a type parameter its type, the call needs explicit
type arguments: a parameter default (`firstOf()` with `xs: list[T] = []`),
`None` (`ident(None)`), an unannotated local (`r = make()`), or an empty
`[]` / `{}` where the result must be an instantiation the context does not
fix (`boxed(Box([]))` with `boxed[U](b: Box[U])`) is a compile error
suggesting `firstOf[int]()` / `Box[int]([])`. Explicit type arguments also
type the defaults (`firstOf[str]()` passes an empty `list[str]`). An empty
literal whose result may be anything (`count([])`, `b = Box([])`) makes
the type parameter `any`.

Lambdas passed to a generic function or method take their parameter types
from the type arguments known at the call, and their result binds the
rest, like Go's own inference: the receiver's type arguments first
(`it: Iter[int]` gives `T = int`), then typed arguments, then untyped
literals, and last lambdas and function references (builtins included:
`mapList(words, len)`). No annotation or conversion is needed, and a
callback of the wrong type (an annotated parameter, the body's result or
the parameter count) is a Lam error:

```lammergeier fragment
func mapList[T, U](xs: list[T], fn: func(T) -> U) -> list[U] { ... }
func fold[T, A](xs: list[T], initial: A, fn: func(A, T) -> A) -> A { ... }

strs: list[str] = mapList([1, 2], lambda n: f"{n}!")       # n: int, U = str
total: int = fold([1, 2, 3], 0, lambda acc, x: acc + x)    # A = int
lens: list[int] = mapList(["a", "bb"], len)
```

Built-in constraints:

| Lam name     | Go constraint                                |
|--------------|----------------------------------------------|
| `any`        | `any`                                        |
| `comparable` | `comparable`                                 |
| `ordered`    | `~int \| ~int64 \| ~float64 \| ~string`      |
| `number`     | `float64 \| int`                             |
| `int`, `str` | `int`, `string` — exact-type fast paths      |

A type parameter used as a set element or a dict key (`set[T]`,
`dict[K, V]`, `dict[str, set[T]]`) in a signature, a field or a body is a Go
map key, so it is declared `comparable` (`func count[T](s: set[T])` lowers
to `func Count[T comparable](s map[T]bool)`); so is a type parameter passed
on to such a parameter, explicitly (`Bag[T]`, `distinct[T](xs)`) or by
inference (`distinct(xs)` with `xs: list[T]`). An explicit constraint whose
types are all comparable (`ordered`, `number`, `int`, `str`) is kept, and an
interface constraint is combined with `comparable`. `sorted(s)` of a
generic `set[T]` (or `sorted(d)` of a `dict[K, V]`) sorts like `sorted` of
a generic `list[T]` (values compared by kind at run time).

```lammergeier
func count[T](s: set[T]) -> int { return len(s) }
func distinct[T](xs: list[T]) -> list[T] {
    seen: set[T] = set()
    for x in xs { seen.add(x) }
    return sorted(seen)
}
print(count({1, 2, 3}), count[str]({"a"}), distinct([3, 1, 3]))   # 3 1 [1 3]
```

Inside a generic body, values of a type parameter support the operators its
Go constraint allows (`total + x` with `T: number`), and an untyped numeric
constant initialises or is returned as a type parameter whose constraint
only holds numbers (`number`, `int`, `float`): `t: T = 0` in
`class Stats[T: number]`. An unconstrained `T` (`any`) does not accept `0`.

Any unrecognised name passes through verbatim, so you can use an
imported interface directly:

```lammergeier
func write_json[T: fmt.Stringer](value: T) -> str {
    return value.String()
}
```

Classes take the same clause, and every method automatically
receives the class's type parameters on its receiver:

```lammergeier
class Stack[T] {
    items: list[T] = []
    func push(self, v: T) { self.items.append(v) }
    func pop(self) -> T { return self.items.pop() }
}

func main() {
    s: Stack[int] = Stack[int]()   # NewStack[int]()
    s.push(42)
    print(s.pop())
}
```

The constructor call site uses `ClassName[ArgTypes](...)`; the
transpiler rewrites that to `NewClassName[ArgTypes](...)` — which is
the zero-value constructor Lam already emits for every class, now with
type arguments threaded through. Static methods of a generic class
inherit the class's type parameters automatically:

```lammergeier
class Box[T] {
    static func wrap(x: T) -> T { return x }
}
# -> func Box_wrap[T any](x T) T
```

A method may declare its own type parameters next to the class's
(`map[U]` changing the element type of a container). Go methods cannot
have type parameters, so such a method lowers to a package-level generic
function taking the receiver first, and its calls are rewritten
(`b.map(f)` -> `Box_Map(b, f)`); the call is written like any method
call and chains (`b.map(f).map(g)`). These methods are not virtual: a
subclass cannot override one (it is a compile error; give the subclass
method another name).

```lammergeier
class Box[T] {
    func init(self, value: T) { self.value: T = value }
    func map[U](self, fn: func(T) -> U) -> Box[U] {
        return Box[U](fn(self.value))
    }
}
# -> func Box_Map[T any, U any](s *Box[T], fn func(T) U) *Box[U]

b: Box[int] = Box[int](3)
label: Box[str] = b.map(lambda x: f"n={x * 2}")   # x: int, U = str
```

A local annotated with a generic class but no type arguments takes them
from its initializer (`it: Iter = Iter.range_(0, 3)` is an `Iter[int]`);
everywhere else (parameters, fields, returns, locals without a value) a
generic class needs its type arguments (`it: Iter[int]`).

A class may inherit from a generic instantiation. The Go struct embeds
`*Box[int]`, the parent is built with `NewBox[int](...)`, and inherited
fields and methods use the bound types (`b.get()` is an `int` below);
virtual dispatch and field defaults work as for any parent. A generic
class can pass its own parameter on (`class Named[T](Box[T])`).

```lammergeier
class Box[T] {
    func init(self, value: T) {
        self.value: T = value
    }
    func get(self) -> T {
        return self.value
    }
}

class IntBox(Box[int]) {
    func init(self, value: int) {
        base.init(value)
    }
    func doubled(self) -> int {
        return self.value * 2
    }
}

func main() {
    b: IntBox = IntBox(21)
    n: int = b.get()
    print(n, b.doubled())             # 21 42
}
# Output:
# 21 42
```

An override of a generic parent's method is written with the bound types:
in `class Users(Registry[User])`, the parent's `row(self, item: T) -> str`
is overridden by `row(self, item: User) -> str` (and `-> T`, `list[T]`
become `-> User`, `list[User]`); another
type is an `error[inheritance]` naming the bound type (`expected (User)`).
The parent's own methods and calls through a `Registry[User]` value run the
override, also when the parent is declared in another module and through a
generic intermediate class (`class Named[U](Registry[U])`, `class
Tags(Named[str])`):

```lammergeier fragment
class Registry[T] {
    func init(self) {
        self.items: list[T] = []
    }
    func row(self, _item: T) -> str {
        return "?"
    }
    func render(self) -> str {
        out = ""
        for it in self.items {
            out += self.row(it) + ";"
        }
        return out
    }
}

class Users(Registry[User]) {
    func row(self, item: User) -> str {
        return "user:" + item.name
    }
}
```

`return None` in a `-> T` (or a `T` field set to `None`) is `None` of the
type argument: a class reference, an interface value, `html` / `xml` /
`json` with a class / interface / markup `T`, and a `TypeError: None is not
an int` at run time with a value type `T` (`Shelf[int]`), which cannot be
`None`: return a `Result[T]` from generic code that may find nothing.

---

## Importing Custom Libraries

Create `.lam` library files and import them:

**`myhelper.lam`:**

```lammergeier
func double(x: int) -> int {
    return x * 2
}

func main() {
    pass
}
```

**`main.lam`:**

```lammergeier fragment
from myhelper import double

func main() {
    print(double(5))  # 10
}
```

### Aliasing imports with `as`

Functions, constants, classes and interfaces are imported by name with
`from X import A` and can be renamed locally with `from X import A as B`:

```lammergeier
from lamerrors import Result as R, Error as E

func bad() -> R {
    return R.Err(E("parse", "bad input"))
}
```

Aliasing is a local-binding convenience: the library still exports its
canonical names, so two files can alias the same symbol differently without
conflicting. Unused aliases trigger the same `unused import` warning as
unused plain imports (the alias name is cited in the warning, not the
original).

### Module imports and namespaces

`import X` (or `import X as Y`) binds the module itself; its members are then
reached with `X.name` / `Y.name` — functions, constants, classes, static
methods and type annotations alike. Scoped packages (`@scope/pkg`) cannot be
written as qualifiers, so they must be imported with an alias:

```lammergeier fragment
import helpers
import @lam/jwt as jwt

func main() {
    print(helpers.double(4))
    token: str = jwt.Jwt.signHS256({"sub": "u1"}, "secret").unwrap()
    print(len(token) > 0)
}
```

`import @lam/jwt` without `as` is a compile error that suggests the alias.

A module next to the importing file (or in a parent package) can be imported
the same way with a relative path: `import .kit as ui` binds the sibling
`kit.lam` (or `kit/__init__.lam`), `import ..shared.util as util` goes one
package up first. Like `from .kit import name`, a relative path is resolved
from the importing file only (never through the stdlib / extlibs / project
search). The alias is required (a relative path cannot be written as a
qualifier): `import .kit` alone is an error suggesting `import .kit as kit`.

```lammergeier fragment
# lib/shop/views.lam
import .kit as ui           # lib/shop/kit.lam
import ..common.text as tx  # lib/common/text.lam

func header(l: ui.Listing) -> html {
    return ui.page(tx.title(l.name)) + ui.badge(true)
}
```

Every module sees only its own definitions, its imports and the builtins,
even though all modules are compiled into one Go package. Using another
module's function, constant, class or interface (in code or in a type
annotation) without importing it is an `undefined name` / `unknown type`
error in that module, with the import to add; importing a name the target
module does not declare is an `import resolution failed` error, and so is
a relative import of a module that does not exist (`from .missing import
Thing`, `import ..gone as g`), reported with its line and the paths
searched. Raw `go!` code is not checked.

Modules may import each other (`pkg/scope.lam` importing `.conn`, which
imports `.scope`): each sees the other's names, and any module of such a
cycle can be built as the program entry (`lamc pkg/scope.lam`), its own
declarations then reaching the modules that import it back.

Every module of the program gets the **full semantic check**, not only the
compiled file: project modules, `extlibs` packages and the stdlib, each
once, in its own scope and with what it imports (the signatures, overloads,
classes, generic classes, interfaces, constants and module-level variables
of the imported modules, also re-exported by a package `__init__.lam` or
reached through `import .m as m`). A type error, a wrong call, a JSON or
markup misuse in an imported module is reported at that module's file and
line instead of failing in `go build` (before 4.3.0 imported modules only
got these name checks). Warnings (unused names, dropped results) stay those
of the compiled file; an imported module only adds its import advisories.
A module that checks clean is remembered in the compile cache (keyed by
the compiler, the module and every module it imports), so a rebuild only
checks what changed (`--no-cache` checks everything).

```text
error: semantic check failed for lib/app/web/views.lam
  line 5: error[undefined]: undefined name `queryValues`
  help: did you mean `from app.web.forms import queryValues`?
```

Every module has its own namespace for top-level **functions, constants,
module-level variables, classes and interfaces**: two libraries may both
define `tag()`, `Version`, `counter` or `class Config`, and each keeps using
its own. A name only has to be unique where it is used:

```lammergeier fragment
from alpha import tag              # alpha's tag()
import beta as b                   # b.tag() is beta's tag()
from gamma import tag as gammaTag  # aliased because `tag` is already bound

func main() {
    print(tag(), b.tag(), gammaTag())
}
```

Defining a top-level `tag` and also importing another module's `tag` without
`as` is an error that suggests an alias (`from alpha import tag as alphaTag`).
The same works for classes (`from settings import Config as SettingsConfig`
next to your own `class Config`). Names that differ only in the case of their
first letter (`userColumns()` in one module, `UserColumns` in another) are
namespaced the same way, because exported Go identifiers capitalise the first
letter. Within one module, a const or variable whose name differs from a
function, class or interface only in that letter (`const Languages` next to
`func languages()`, `Point` next to `class point`) gets a module-qualified Go
name; Lam code (including `go!` blocks of that module) keeps using both
names. One function may be reached both ways in a file (`import m as p` with
`from m import load`: `p.load()` and `load()` are the same function).

Two exceptions keep their names and are still reported by the link-time clash
diagnostic if something else in the program defines the same name in the
**main** file: definitions in the main file itself, and the classes that
compiler-generated code uses (`Result` and `Error` from `lamerrors`, `Strings`
from `lamstrings`). A *library* may still define its own `Error`.

Raw `go!` code follows these renames for its own module's definitions and for
names it imports without an alias (`from one import Config` → `NewConfig()` in
`go!` keeps working). It cannot follow an aliased import or a module reached
only indirectly: there, use the generated Go name (`NewConfig__one`, `Tag__alpha`;
see [Transpilation](#/docs/transpilation)).

A class's Go constructor is `New<Class>`. When that is also the Go name of
another definition anywhere in the program — a class or interface `NewSite`
next to `class Site`, a function `newSite()` (`NewSite`) — the definition keeps
its name and the constructor of `Site` becomes `NewSite__ctor` (a const or
variable named `NewSite` gives way instead and gets a module-qualified Go
name). Lam code is unaffected: `Site(...)`, `Site.make()`, subclasses,
`isinstance` and imports work as usual, in one module and across modules.
Raw `go!` code of a module that does not see the other `NewSite` keeps calling
`NewSite(...)` (it is rewritten, like the stdlib's `NewError(...)` next to a
user class `NewError`); where both are visible, `NewSite` is the other
definition and the constructor is `LAMMERGEIER.Site(...)` (or
`NewSite__ctor(...)`).

Library files are resolved in three layers, in this order:

1. **Stdlib** — `<compiler>/lib/`. Always wins, so users can't
   accidentally shadow a core module.
2. **Extlibs** — third-party libraries, in priority order:
   a. `--extlibs DIR` CLI flag (repeatable).
   b. `LAMC_EXTLIBS` env var (colon-separated list).
   c. `<source-dir>/extlibs/` — per-project vendored deps.
   d. `~/.lammergeier/extlibs/` — user-global install path.
3. **Project** — the source file's own directory, then its
   `lib/` subdirectory.

The file extension is `.lam`; a library may also be a directory
containing `__init__.lam`. Package submodules use dotted import paths:

```text
lamwebp/
├── __init__.lam
├── codec.lam
└── io/
    └── files.lam
```

```lammergeier fragment
from lamwebp.codec import Decoder
from lamwebp.io.files import readWebp
```

Module paths preserve the author's casing. `snake_case`, `camelCase`,
`PascalCase`, and `SCREAMING_SNAKE_CASE` are all valid, including scoped
packages such as `from @AliceTeam/LamWebP import Decoder`. Scoped package
families may add segments, as in `from @lam/vulture/ws-plugin import WebSocket`.
Imports are case-sensitive and must match the `.lam` filename, package
directory, and `library.name` spelling exactly. Plain module segments remain
Lam identifiers, so use `_` rather than `-`; scoped path segments may use
hyphens after their first character.

Each import bundles that module plus its transitive imports. A package
`__init__.lam` may re-export submodule names with a normal `from` import,
so `from lamwebp import Decoder` can remain the concise public API. See
[`third_party_libraries.md`](#/docs/third_party)
for the distribution / install workflow that layers on top of
the resolver.

---

## Standard Library

All standard library modules use OOP-style static classes with camelCase naming:

| Module           | Class                              | Description |
|------------------|------------------------------------|-------------|
| `lamerrors`      | `Result`, `Error`                  | Structured errors and `Result` (Ok/Err/unwrap/unwrapOr) for the `?` and `do/catch` system. See [Errors & Results](#errors--results) |
| `lammath`        | `Math`                             | Math functions (sqrt, sin, cos, pow, log, etc.) |
| `lamstrings`     | `Strings`                          | String utilities (repeat, contains, trim, split, join, etc.) |
| `lamtemplate`    | `Template`, `HtmlTemplate`         | Result-based Go text templates and autoescaped HTML templates rendering native `html`, with file, named-template, and helper support |
| `lamtime`        | `Time`                             | Duration units/arithmetic plus Unix time, sleeps, parsing, formatting, and measurement |
| `lamcron`        | `Cron`                             | Cron scheduling with standard/seconds-aware expressions, descriptors, and lifecycle controls |
| `lamconv`        | `Conv`                             | Return-type-overloaded `parse` for decimal int/float/bool plus explicitly named hex/octal/binary parsers |
| `lamos`          | `Os`, `File`, `FileLineGenerator`  | Result-based OS/filesystem helpers, streaming file lines and batches, and `waitForSignal` |
| `lamjson`        | `Json`                             | Native `json` runtime, Result-based encode/decode/pretty, validation, and dict/list conversion |
| `lamyaml`        | `Yaml`                             | Result-returning YAML encoding, decoding, and multi-document decoding |
| `lamxml`         | `Xml`                              | Native `xml`: `Xml.parse` (well-formed check), escaping, dict/list encoding and shape-shifting decode |
| `lamhtml`        | `Html`                             | Native `html`: lenient `Html.parse` and escaping |
| `lami18n`        | `Translations`                     | Translated texts from `<dir>/<lang>/*.json` with a fallback language, `{name}` parameters as plain text or escaped `html`, `missing` keys and `Accept-Language` negotiation |
| `lammarkup`      | `Markup`                           | Runtime of the native `html` / `xml` types (imported automatically) |
| `lamrandom`      | `Random`                           | Pseudo-random values and secure bytes/tokens; UUID generation belongs to `lamuuid` |
| `lamsort`        | `Sort`                             | Generic natural/comparator sorting, asc/desc checks, named algorithms, reverse, and lazy sorted generators |
| `lamre`          | `Re`                               | Result-returning regex match, find, findAll, replaceAll, split, and groups |
| `lamhttp`        | `Http`, `HttpClient`, `HttpResponse`, `HttpCookie`, `HttpServer` | Overloaded native-JSON requests, response headers/cookies, and a blocking server (`Http.serve`) |
| `lamsmtp`        | `Smtp`, `Mail`                     | Result-based SMTP delivery and MIME mail construction for text, HTML, and attachments |
| `lamdb`          | `Db`, `Tx`, `QueryBuilder`, `Row`  | Database connectivity (connect, exec, query, transactions, query builder) and typed row values (`Row.int`, `Row.str`, `Row.time`, `Row.strList`, `Db.textArray`) |
| `lammigrate`     | `Migrator`, `SchemaBuilder`        | SQL migration batches and portable programmatic schema helpers |
| `lamhash`        | `Hash`                             | Hashing (sha256, sha1, sha512, md5, crc32) plus HMAC (hmacSha1/256/512), `constantTimeEquals`, `verifyHmacSha256` |
| `lamcrypto`      | `Crypto`, `CryptoKeyPair`, `CryptoCertificate` | Secure random data, AES-GCM envelopes, PBKDF2 and bcrypt password hashes, PEM keys/signatures, and X.509 metadata |
| `lambase64`      | `Base16`, `Base32`, `Base64`, `Hex` | Standard/raw Base16/Base32/Base64 codecs and compatibility aliases |
| `lampath`        | `Path`                             | Variadic path joining plus base/dir/ext/abs/glob/existence/splitting helpers |
| `lamcsv`         | `Csv`, `CsvReader`                 | Result-based CSV parsing/formatting and lazy row/batch streaming |
| `lamfmt`         | `Fmt`                              | Formatting (sprintf, printf, println, hex, binary, octal, padLeft, padRight, center, formatFloat — fixed decimals or the shortest exact text, repr) |
| `lamurl`         | `Url`                              | URL parsing (parse, host, path, scheme, encode, decode) |
| `lamlog`         | `Log`                              | Logging (info/warn/error/debug/fatal plus infof/warnf/errorf/debugf/fatalf) |
| `lambytes`       | `Bytes`                            | Byte/hex utilities (toBytes, fromBytes, hexEncode, hexDecode) |
| `lamexec`        | `Exec`, `ExecCommand`, `ExecResult` | Typed execution with env/cwd/stdin, timeout, cancellation, and captured output |
| `lamunicode`     | `Unicode`                          | Unicode/UTF-8 (runeCount, isValid, isLetter, isDigit, etc.) |
| `lamenv`         | `Env`                              | String, typed, and Result-based environment access, lenient `flag` and `list` reads, plus set/unset/all |
| `lamdatetime`    | `DateTime`                         | Date/time formatting and parsing in IANA zones (zone database compiled in) |
| `lamdatastructures` | `Queue`, `Deque`, `Stack`, `Set`, `Heap`, `PriorityHeap` | Canonical collection implementations with Result-returning empty-state operations |
| `lamstack`       | `Stack`                            | Compatibility re-export from `lamdatastructures` |
| `lamqueue`       | `Queue`, `Deque`                   | Compatibility re-exports from `lamdatastructures` |
| `lamdeque`       | `Deque`                            | Compatibility re-export from `lamdatastructures` |
| `lamheap`        | `Heap`, `PriorityHeap`             | Compatibility re-exports from `lamdatastructures` |
| `lamset`         | `Set`                              | Compatibility re-export from `lamdatastructures` |
| `lamstats`       | `Stats`                            | Statistics (sum, product, mean, median, mode, variance, sampleVariance, stddev, minVal, maxVal, range_, percentile) |
| `lamcompress`    | `Compress`                         | Compression (gzip/gunzip and zlibDeflate/zlibInflate; outputs base64 strings) |
| `lamnet`         | `Net`, `TcpConn`, `TcpListener`, `UdpConn`, `UdpPacket` | Result-based DNS and TCP/TLS/UDP sockets; reads use `receive` / `receiveFrom` |
| `lamcli`         | `Cli`                              | CLI args/positionals and overloaded string/integer `getFlag` |
| `lamtest`        | `Test`                             | Assertion/test framework (assertTrue, assertFalse, assertEqual, assertNotEqual, assertNil, assertNotNil, assertLen, assertContains, assertAlmostEqual, describe, pass, fail, summary) |
| `lamconcurrency` | `Channel`, `WaitGroup`, `Mutex`, `RWMutex`, `Atomic` | Blocking `send` / `receive`, awaitable `asyncSend` / `asyncReceive`, immediate `offer` / `poll`, and synchronization primitives |
| `lamcontext`     | `Context`                          | Cancellation trees, unit-aware expiration, inherited values, bounded waits, signal-cancelled roots (`onSignals`), and native Go context interop |
| `lamactor`       | `Mailbox`, `ActorRef`, `ActorSystem` | Actor messaging; mailboxes share Channel's blocking, awaitable, and immediate Result APIs |
| `lamretry`       | `Retry`                            | Result-aware retries and predicate polling with capped exponential backoff and optional jitter |
| `lamratelimit`   | `TokenBucket`                      | Goroutine-safe token-bucket rate limiting with blocking and immediate acquisition |
| `lamarray`       | `Array`, `Matrix`                  | NumPy-style numerics backed by **gonum** — `fromList`, `zeros`, `ones`, `linspace`, `arange`, element-wise add/sub/mul/div, BLAS `matmul`, `mulVec`, `transpose`, `inverse`, `det`, `trace`, `solve`, `dot`, `norm`, reductions (sum/mean/std/min/max/argMin/argMax) |
| `lamdata`        | `DataFrame`, `Series`, `DataFrameGroups` | Pandas-style dataframes backed by **go-gota** — overloaded text/native-JSON `readJSON`, generic typed `mutate`/`Series.from`, native `json(frame)`, selection/filtering/sorting/joins/grouping, CSV/JSON output, and Series statistics |
| `lamschema`      | `Schema`                           | JSON Schema validation (draft-07) via `xeipuuv/gojsonschema` with compile-once caching; declarative validation reusable as OpenAPI specs |
| `lamiter`        | `Iter[T]`                          | Typed lazy iterator combinators: `fromList`, `range_`, `count`, `repeat`; `map`, `filter`, `take`, `drop`, `takeWhile`, `dropWhile`, `enumerate`, `chain`; terminals `toList`, `forEach`, `reduce`, `count_`, `first`, `anyMatch`, `allMatch` |
| `lamcache`       | `LruCache`, `TtlCache`             | In-memory caches — fixed-capacity LRU (eviction on overflow) and per-entry TTL (lazy expiry on read), both goroutine-safe |
| `lamuuid`        | `Uuid`                             | RFC 4122 UUID generation: `v4` (cryptographically-random), `v7` (time-ordered, k-sortable), plus `nil_`, `isValid`, `parse` |

The HTTP server is distributed separately as `@lam/vulture`; its standard,
WebSocket, and tus integrations are `@lam/vulture/std-plugin`,
`@lam/vulture/ws-plugin`, and `@lam/vulture/tus-plugin`. Their current releases
(2.0.1, 2.0.2, 2.0.1 and 3.0.1) are tested with `lamc` 1.19 and support 1.18
and newer. See the [official package catalog](#/docs/libraries)
for installation and imports.

**Example:**

```lammergeier
from lammath import Math
from lamconv import Conv
from lamerrors import Result
from lamfmt import Fmt

func main() {
    print(Math.sqrt(25.0))       # 5
    print(Math.pi())             # 3.141592653589793
    print(Fmt.hex(42))           # 2a
    result: Result[int] = Conv.parse("123")
    parsed: int = result.unwrap()
    print(parsed)                # 123
}
# Output:
# 5
# 3.141592653589793
# 2a
# 123
```

---

## Raw Go Injection (go!)

Embed raw Go code directly using `go! { ... }`:

```lammergeier
func main() {
    go! {
        import "fmt"
        fmt.Println("Hello from raw Go!")
    }
}
```

### Inline Go Expressions

Use `go!(expr)` for single Go expressions inline:

```lammergeier
go! {
    import "time"
    import "strings"
}

func main() {
    year: int = go!(time.Now().Year())
    upper: str = go!(strings.ToUpper("hello"))
    print(year)
    print(upper)
}
```

### Calling Lam functions from raw Go

Raw Go in a `go! { }` block or a `go!(...)` expression may call a top-level
function of its own module, or one imported without `as`, by its Lam
spelling: the call is lowered to the function's Go name (`options("a")` →
`Options("a")`, or the module-qualified name when two modules define the
same function). Constants and module variables keep their names, so they
need no rewriting:

```lammergeier
const Origin: str = "https://x.test"

func options(r: str) -> str { return r + "!" }

go! {
    func helper(a string, b string) string { return a + b }
}

func main() {
    s: str = go!(helper(options("a"), Origin))   # helper(Options("a"), Origin)
    print(s)
}
```

Only calls (`name(`) outside strings and comments and not after a `.` are
rewritten. A name keeps its Go meaning when a Lam local in scope, the raw Go
of the same Lam function (`options := func(...)`, a parameter, `var`) or a
package-level `go!` block of the module declares it; overloaded functions and aliased
imports are not followed. `LAMMERGEIER.<name>` (below) and the Go name itself
always work.

### Scoping inside `go!` blocks

A `go!` block is a verbatim paste into the generated Go source — apart from
the Lam function calls above, module renames and `LAMMERGEIER.*` references,
Lam does **not** rewrite identifiers inside it, with one exception: in a
**class method** the bare receiver is renamed and `self.<Field>` is
rewritten to use it. Knowing exactly what each shape gives you prevents
the most common stdlib-extension pitfall: relying on a name that simply
isn't bound in the surrounding Go scope.

#### Inside class methods — `s` and `self.<Field>` are bound

The transpiler emits class methods as Go methods with receiver `s` and
rewrites every `self.X` reference inside the body — including those
that appear inside a `go!` block — to `s.<TitleCased X>`:

```lammergeier
# GOOD — inside a method, self/s and self.<Field> are both usable.
class Counter {
    func init(self, start: int) {
        self.value: int = start
    }

    func bump(self) {
        go! {
            // ``self.value`` is rewritten to ``s.Value`` automatically.
            self.value += 1
            // You may also use the receiver directly.
            s.Value += 1
        }
    }
}
```

Both `self.value` and `s.Value` mean the same thing here. The receiver
name (`s`) is the same one the struct emitter uses; field names are
title-cased to match Go's exported convention. When the method (or
constructor) itself uses the name `s` — a parameter `func init(self, s:
int)`, a local, a global it reads — the receiver is named `_lamS` instead so
the two don't collide; write `self.<field>` in its `go!` blocks.

#### Inside top-level functions — neither `s` nor `srv` is implicitly bound

A top-level function gets no implicit receiver. References to `s` or
`srv` inside a top-level `go!` block resolve through normal Go scoping,
which means: only what your Lam function actually declared as a
parameter (or what a surrounding top-level `go!` block declared as a
package-level Go var) is visible. There is **no compiler magic** that
binds `s` or `srv` for you.

```lammergeier fragment
# GOOD — `srv` is a Lam parameter, so it's a Go local in the emitted
# function and can be referenced inside `go!` directly.
func myPlugin(srv: Server) {
    go! {
        srv.OnRequestHooks = append(srv.OnRequestHooks, func(req *Request, res *Response) {
            // ...
        })
    }
}
```

```lammergeier error
# BAD — `s` is not a parameter and there's no class method context.
# The compiler rejects it: `s` is only the receiver alias inside class methods.
func brokenPlugin() {
    go! {
        s.OnRequestHooks = append(s.OnRequestHooks, ...)   // error
    }
}
```

#### Sharing state across handlers — package-level Go vars

HTTP handlers are typically lambdas, closures, or top-level functions —
none of which have a `self`/`s` to hang state on. The canonical pattern
is to declare a Go-level package var (or a `sync.Mutex`-protected
struct) in a **top-level** `go!` block and capture it from inside the
handler's own `go!` block:

```lammergeier fragment
# GOOD — a package-level Go var declared at module top, shared safely
# across all handlers via `sync/atomic`.
go! {
    import "sync/atomic"
    var lamRequestHits int64
}

func incrementHits(req: Request, res: Response) {
    go! {
        atomic.AddInt64(&lamRequestHits, 1)
    }
}

func readHits() -> int {
    n: int = 0
    go! { n = int(atomic.LoadInt64(&lamRequestHits)) }
    return n
}
```

```lammergeier fragment
# BAD — declaring the counter inside the handler resets it on every
# request, and `srv` doesn't carry it for you either.
func incrementHits(req: Request, res: Response) {
    go! {
        var hits int64       // NEW VARIABLE EVERY REQUEST
        atomic.AddInt64(&hits, 1)
    }
}
```

If you need *per-server* (rather than process-global) state, store it
on the `Server` instance via `srv.decorate("name", value)` and read it
back with `req.dec("name")` from inside handlers.

---

## Default Parameter Values

Functions and methods support default values:

```lammergeier
func greet(name: str, greeting: str = "Hello") -> str {
    return f"{greeting}, {name}!"
}

print(greet("Alice"))        # Hello, Alice!
print(greet("Bob", "Hi"))    # Hi, Bob!
```

Defaults work in constructors and static/instance methods too.

A default is evaluated where the function is defined, not where it is
called: `func pick(n: int = Size)` in one module uses that module's `Size`
even when the caller (or another module) declares its own `Size`, and an
imported constant used as a default (`from cfg import Size as S` then
`n: int = S`) keeps meaning that constant.

A default is a value of the parameter's type, checked like an assignment:
`errors: list[FieldError] = {}` or `limit: int = "10"` is a Lam error, and
`None` is a default only for references and for the empty value of a
collection (lists, dicts, sets, classes, interfaces, `html`, `json`, `any`;
`name: str = None` is an error: use a default `str` or `any`).

> **Note:** Variadic functions (`*args`) are excluded from default filling.

---

## Named (Keyword) Arguments

Any function, method, or constructor parameter can be filled by
name at the call site. Named arguments may appear in any order
and may be mixed with positional arguments — positionals come
first, then keywords:

```lammergeier
func greet(name: str = "world", times: int = 1, suffix: str = ".") {
    for i in range(times) { print(f"hello, {name}{suffix}") }
}

greet()                                   # hello, world.
greet(name="alice")                       # hello, alice.
greet(times=3, suffix="!")                # 3× hello, world!
greet("bob", suffix="?", times=2)         # 2× hello, bob?
# Output:
# hello, world.
# hello, alice.
# hello, world!
# hello, world!
# hello, world!
# hello, bob?
# hello, bob?
```

Named arguments work with constructors and methods exactly the
same way:

```lammergeier
class User {
    func init(self, name: str = "anon", role: str = "guest") {
        self.name: str = name
        self.role: str = role
    }
}

u = User(role="admin", name="bob")        # order doesn't matter
```

Rules:

- A keyword that doesn't match a parameter is rejected at compile
  time with an `unknown keyword argument` error listing the valid
  parameter names.
- Supplying the same parameter both positionally and by keyword is
  rejected with a `given both positionally and as a keyword` error.
- Keywords cannot fill the variadic slot of a `*args` function;
  pass those positionally.

---

## Function Overloading

Functions with the same name can differ by arity, parameter types, or return
type. Lam records each complete signature and picks a matching variant at every
call site.

### By arity

```lammergeier
func describe(name: str) -> str {
    return f"Name: {name}"
}

func describe(name: str, age: int) -> str {
    return f"Name: {name}, Age: {age}"
}

print(describe("Alice"))      # Name: Alice
print(describe("Bob", 30))    # Name: Bob, Age: 30
```

### By parameter type (same arity)

```lammergeier
func describe(value: int) -> str {
    return f"int: {value}"
}

func describe(value: str) -> str {
    return f"str: {value}"
}

func describe(value: list[int]) -> str {
    return f"list[int]: {value}"
}

print(describe(42))            # int: 42
print(describe("hi"))          # str: hi

nums: list[int] = [1, 2, 3]
print(describe(nums))          # list[int]: [1 2 3]
```

The compiler picks a variant by inferring the Go type of every
positional argument: typed locals (`nums: list[int]`) participate
through the variable-type table, literals through their
expression shape (`42` → `int`, `"hi"` → `string`, `1e21` and `2.5` →
`float`, `[1, 2, 3]` → `[]int`), and a call of a function or static method
through its declared result (`Html.sanitize(Html.parse(s), policy)` picks the
`html` variant). Keyword arguments are matched to each variant's parameter
names, in any order: with `grouped(value: int, decimals: int = 0)` and
`grouped(value: float, decimals: int = -1)`, `grouped(2.5, decimals=1)` is the
`float` one. When no variant matches exactly, the variant every argument can
be passed to wins, the closest first: an exact type, then a conversion (an
`int` to a `float` parameter, a list / dict literal to `list[any]` /
`dict[str, any]`), then `any`; so `fail(2.5, {"a": 1})` picks
`fail(code: float, attrs: dict[str, any])` over `fail(message: str, attrs:
dict[str, any])`. If argument or return context cannot distinguish
otherwise viable variants, dispatch falls back deterministically to the
first matching source-order definition.

### By return type

Overloads may have identical parameters and different return types. The compiler
uses the expected type from an annotated assignment, the enclosing function's
return type, or the receiving function parameter:

```lammergeier
class Parser {
    static func parse(value: str) -> int { return len(value) }
    static func parse(value: str) -> str { return f"parsed:{value}" }
}

size: int = Parser.parse("lam")
label: str = Parser.parse("lam")

func show(value: str) { print(value) }
show(Parser.parse("lam"))

func parsedLabel() -> str {
    return Parser.parse("lam")
}
```

Generic payload annotations participate in this selection. Although
`Result[T]` erases to one runtime Go `*Result`, the compiler retains payloads in
its overload keys, so identical `(str)` parameters may distinguish
`Result[int]`, `Result[float]`, and `Result[bool]` returns. A payload-typed local
is the clearest context when the call is nested inside propagation, collection,
or other erased-runtime expressions.

If no expected type can distinguish otherwise viable variants, Lam chooses the
first matching definition in source order. Do not rely on that fallback when
variants have different behavior; add a specific annotation instead.

### Class method overloads

Instance and static methods follow the same signature rules. Instance signatures
exclude `self`; static signatures include every parameter. A class cannot mix a
static and instance overload under one name. Return-type context applies equally
to methods and top-level functions.

```lammergeier
class Formatter {
    static func render(value: int) -> str { return f"int:{value}" }
    static func render(value: str) -> str { return f"str:{value}" }

    func describe(self, value: int) -> str { return f"int:{value}" }
    func describe(self, value: str) -> str { return f"str:{value}" }
}
```

Overload metadata crosses imports and inheritance boundaries. Interfaces may
declare overload sets; an implementing class must provide every signature.

### Mangling rules

Each variant is emitted with a stable Go-name suffix:

- **Different arities** → `Name_<argcount>` (the historical form).
- **Same arity, different parameter types** → `Name_<argcount>_<sigSuffix>`.
- **Same parameters, different return types** →
  `Name_<argcount>_<sigSuffix>_ret_<returnSuffix>`.
  Suffixes are built from Go types — `int`, `str`, `float64`, `sliceOfInt`,
  `mapOfStrToInt`, `ptrFoo`, … — so symbols remain stable and unique. Example:

  ```text
  describe(int)          → Describe_1_int
  describe(str)          → Describe_1_str
  describe(list[int])    → Describe_1_sliceOfInt
  describe(int, int)     → Describe_2_int_int
  describe(str, int)     → Describe_2_str_int
  parse(str) -> int      → Parse_1_str_ret_int
  parse(str) -> str      → Parse_1_str_ret_str
  ```

The duplicate-definition checker keys on
`(name, arity, parameter-type-signature, return-type-signature)`, so only
complete signature duplicates are rejected.

> **Note:** Variadic functions (`*args`) cannot be overloaded.

---

## Compilation

```bash
# Compile to binary
./lamc source.lam

# Compile and run
./lamc source.lam --run

# Emit generated Go source
./lamc source.lam --emit-go

# Emit AST
./lamc source.lam --emit-ast

# Transpile only (generate .go file without compiling)
./lamc source.lam --transpile-only

# Specify output path
./lamc source.lam -o mybinary

# Keep generated .go file
./lamc source.lam --keep-go

# Verbose output
./lamc source.lam -v

# Skip the disk caches (parse trees, libraries, checks, Go work directory)
./lamc source.lam --no-cache

# Build worker processes for the per-module work of a large build
# (default: as many as the CPUs and the free memory allow, at most 8;
# 1 = everything in the lamc process; same output for every N)
./lamc source.lam --workers 8

# Per-phase compile times as one JSON line on stderr
./lamc source.lam --timings

# Wipe every cached artefact (also `lamc cache clear`)
./lamc source.lam --clear-cache

# Cache size per kind of entry; trim it to a size now
lamc cache info
lamc cache prune --max-size 500MB

# Skip the pre-emission semantic checker (rare; prefer `--verbose`)
./lamc source.lam --no-semantic-check
```

The build pipeline caches its per-module work on disk under
`$XDG_CACHE_HOME/lammergeier/libs/` (or `~/.cache/lammergeier/libs/`,
`LAMC_CACHE_DIR` overrides it), every entry keyed by content and by a
digest of the compiler sources and grammar, so an edit to a `.lam` file or
to the compiler invalidates exactly what depends on it:

1. **Front end** — each module's preprocessed source and parse tree (and
   the import facts read off it), keyed on the module's path and text.
2. **Module metadata** — the classes, signatures, defaults and overloads
   harvested from each module, keyed on its text, its namespace plan and
   the program's interfaces and generic classes.
3. **Semantic checks** — a module that checked clean, keyed on its text and
   the text of every module it imports.
4. **Library transpile results** — the emitted Go source and metadata of
   each library, keyed on its text and the metadata of the whole program
   it is compiled against.
5. **Lark parser** — pickled via `Lark.save()` and keyed on
   `sha256(lark_version || python_minor || grammar)`. A typical
   parser build is ~150–300 ms; loading the cached blob is &lt;10 ms.
6. **Go work directory** — each program builds in a directory of its
   own (`gobuild/`), so `go build` reuses its build cache; `go mod tidy`
   runs again only when the Go imports or pins changed.

A rebuild after editing one module therefore parses only that module,
re-checks it and its importers and transpiles it (every library when its
signatures changed). The caches are best-effort: a corrupt or unreadable
file is treated as a miss and silently overwritten by the next build;
entries are written atomically, so concurrent builds can share the
cache. `--clear-cache` removes them all.

Edits write new entries rather than replace old ones, so the cache has a
size cap: `LAMC_CACHE_MAX_SIZE` (`500MB`, `5GB`, `2GiB`; `0` = unlimited;
default `2GB`). A build that used the cache trims it, at most once every
10 minutes, removing the entries used least recently (every hit marks an
entry used) down to 80% of the cap; `lamc cache prune [--max-size SIZE]`
trims it now and `lamc cache info` shows its size per kind. Only the
compiler's own entries under the cache directory are ever removed;
entries a running build is writing and Go work directories in use are
skipped, and an entry removed under a build is simply computed again.

The per-module work of a large build (checking the imported modules,
transpiling the libraries not yet in the cache) runs in `--workers N` build
worker processes (default: the CPUs the process may use, at most 8, within
its free memory; `LAMC_WORKERS` sets the
default); a small one stays in the `lamc` process. Results are always used
in module order, so the generated Go, the warnings and the errors are the
same for every `N` and with or without the cache.

---

## `LAMMERGEIER.*` — stable namespace for Lam-visible identifiers

`LAMMERGEIER.<name>` is the supported, stable way to reach a
Lam-side identifier from raw Go or to request explicit compiler dispatch in
ordinary Lam. Calls such as `LAMMERGEIER.userFunc()`,
`LAMMERGEIER.UserClass(...)`, `LAMMERGEIER.UserClass.staticMethod()`, and
static-variable reads work directly; existing `go!` behavior remains
compatible. Two layers cooperate behind the scenes:

1. **Compiler-emitted literal aliases.** A tiny fixed table in
   `compiler/syntax/preprocessor.lam` (`Preprocessor.aliases`) rewrites a
   handful of values that *don't* correspond to a Lam-level
   symbol: `LAMMERGEIER.None` and `LAMMERGEIER.nil` both lower
   to a bare Go `nil`. These are textual substitutions performed
   before parsing.
2. **Dynamic symbol dispatch.** Everything else — top-level
   `func`, `class`, `ClassName.staticMethod`,
   `ClassName.staticVar` — is resolved at go-block emission time
   from the symbol table built by the AST walk. The dispatcher
   sees every user-defined identifier *plus* every class /
   static method reachable through the transitive `from X
   import …` graph, so stdlib classes like `lamerrors.Result`
   and `lamerrors.Error` resolve through the same machinery as
   anything you defined yourself. There's no special-casing —
   if `Result` is in scope, `LAMMERGEIER.Result.Ok(v)` works.

| Alias form                                | Lowers to (Go)            | Notes                                                                       |
|-------------------------------------------|---------------------------|-----------------------------------------------------------------------------|
| `LAMMERGEIER.None` / `LAMMERGEIER.nil`    | `nil`                     | Literal alias (no Lam-level symbol)                                          |
| `LAMMERGEIER.Result.Ok(v)`                | `Result_Ok(v)`            | Dynamic — `Result` is the stdlib `lamerrors.Result` class                    |
| `LAMMERGEIER.Result.Err(e)`               | `Result_Err(e)`           | Dynamic — `Err` is a `Result` static method                                  |
| `LAMMERGEIER.Error(k,m,c)`                | `NewError(k,m,c)`         | Dynamic — `Error` resolves to the stdlib class constructor                   |
| `LAMMERGEIER.<userFunc>`                  | `UserFunc` (or unchanged for `private` funcs) | Top-level user function                                  |
| `LAMMERGEIER.<UserClass>(args)`           | `NewUserClass(args)`      | Class instantiation (call form)                                              |
| `LAMMERGEIER.<UserClass>`                 | `UserClass`               | Class type (no trailing call)                                                |
| `LAMMERGEIER.<UserClass>.<staticMethod>(…)` | `UserClass_staticMethod(…)` | Static method                                                              |
| `LAMMERGEIER.<UserClass>.<staticVar>`     | `UserClass_staticVar`     | Static variable                                                              |

The displayed Go names are preferred spellings. If two Lam declarations would
collide after casing/operator/static/overload lowering, the compiler assigns a
readable `__lamN` suffix and routes both ordinary and `LAMMERGEIER` calls
through that same internal mapping. A class constructor whose `New<Class>`
is the Go name of another definition of the program (`class Site` next to
`class NewSite` or `func newSite()`) is `New<Class>__ctor` (`NewSite__ctor`);
`LAMMERGEIER.Site(...)` lowers to it, see
[Module imports and namespaces](#module-imports-and-namespaces). Likewise a
static whose `<Class>_<member>` is another definition's Go name (`Site.make`
next to `class Site_make`) is `Site_make__static`, and
`LAMMERGEIER.Site.make()` lowers to it (see [Static Members](#static-members)).
Classes of one module whose names differ only in the case of their first
letter (`site` and `Site`) are the Go types `Site` and `Site__lam2`, with the
constructors `NewSite` and `NewSite__lam2`.

The compiler's own runtime declares a few package-level Go helpers (`lamNN`,
`lamAs`, `lamGenRun`, ...; `COMPILER_RUNTIME_HELPERS` in
`compiler/model/constants.lam`). A Lam name that keeps its spelling in Go — a
private function, a const, a variable, a local or a parameter — must not be
one of them: ``error[name]: `lamNN` is the Go name of a compiler runtime
helper; rename it``. Public functions, classes and methods are capitalised
in Go (`LamNN`) and are not affected.

Stdlib classes participate in the dispatcher only when they're
imported (directly or transitively): `from lamerrors import Result`
brings `Result` and `Result.Ok` / `Result.Err` into scope; if you
never import `lamerrors`, `LAMMERGEIER.Result` is reported as
unknown. The same rule applies to your own classes — declare the
class (or import it) and it appears in the dispatcher. Private symbols are
available to raw Go in their declaring module but are rejected through a
transitive/imported `LAMMERGEIER` reference with a visibility diagnostic.

Use it from a `go!` block to call back into Lam-defined logic
without hand-mangling Go names:

```lammergeier
func formatGreeting(name: str) -> str {
    return "hello, " + name
}

class Counter {
    func init(self, start: int = 0) {
        self.value: int = start
    }
    static func zero() -> int { return 0 }
}

func main() {
    out: str = ""
    go! {
        // Lam function — compiler emits `FormatGreeting("alice")`.
        out = LAMMERGEIER.formatGreeting("alice")

        // Class instantiation — compiler emits `NewCounter(7)`.
        c := LAMMERGEIER.Counter(7)

        // Static method — compiler emits `Counter_zero()`.
        z := LAMMERGEIER.Counter.zero()
        _ = c; _ = z
    }
}
```

The same alias table inside an unsuffixed Result-returning stdlib helper still works:

```lammergeier fragment
static func decode(xmlStr: str) -> Result {
    go! {
        v, err := decoder.DecodeOne()
        if err != nil {
            return LAMMERGEIER.Result.Err(LAMMERGEIER.Error(
                "XmlError", err.Error(), nil,
            ))
        }
        return LAMMERGEIER.Result.Ok(v)
    }
}
```

The compiler emits a typo-guard diagnostic with a did-you-mean
suggestion when a reference doesn't resolve. The suggestion pool
unifies both layers — literal aliases plus every Lam-level symbol
in scope (user-defined and transitively-imported), so a typo on a
stdlib name (`LAMMERGEIER.Result.OK`) suggests the right casing
just like a typo on a user function does:

```text
error: unknown LAMMERGEIER.* reference in app.lam
  line 8: `LAMMERGEIER.realFunctionTypo` does not resolve to a known symbol — did you mean `LAMMERGEIER.realFunction`?
           7 |     go! {
   >>>     8 |         out = LAMMERGEIER.realFunctionTypo()
           9 |     }

  LAMMERGEIER.* resolves to either of:
    • a compiler-emitted literal alias (for values with no Lam-level symbol):
        - LAMMERGEIER.None
        - LAMMERGEIER.nil
    • a Lam-level symbol in scope (function / class / static member):
        - LAMMERGEIER.Error
        - LAMMERGEIER.Result
        - LAMMERGEIER.Result.Err
        - LAMMERGEIER.Result.Ok
        - LAMMERGEIER.realFunction
        - …
```

The typo guard runs *after* the library import worklist has
finished, so transitively-imported classes (`Result`, `Error`,
…) are already in `extra_valid` by the time the diagnostic
fires — false positives on stdlib names are no longer possible.

**Limitations.** The alias only resolves single-segment user names
(top-level `func`/`class`) and `Class.staticMember`. It does *not*
lift Lam literals, expressions, or local variables — only declared
identifiers. Instance methods need a receiver value at call site
and aren't supported via the alias; static methods and variables are.

---

## Syntax flexibility (JS-style formatting)

Lammergeier deliberately avoids the indentation-sensitivity that
Python enforces. You can format a file however you like as long as
the brace structure parses. The preprocessor handles every common
arrangement:

| Style                 | Example                                   |
|-----------------------|-------------------------------------------|
| K&R                   | `func f() {`                              |
| Allman                | `func f()\n{`                             |
| Single-line           | `func f() { return 42 }`                  |
| Single-statement body | `if x > 0 print(x)`                       |
| Trailing semicolons   | `a = 1;` (also `a = 1;;;`)                |
| Compact if/elif/else  | `if x > 0 a = 1 elif x < 0 a = -1 else a = 0` |
| Allman *and* compact  | `func f()\n{ return 42 }`                 |
| Statement before close| `print(value)}` inside an open block      |
| Backslash continuation| `a + \\\n  b`                               |
| Operator continuation | `ok = a and\n  b` / `x = a +\n  b`         |
| Parenthesised lines   | `v = (\n  "big" if x > 3\n  else "small"\n)` |
| Inline trailing comma | `f(\n    x,\n    y,\n)`                   |
| Empty body            | `class Empty { }` / `func nop() { }`      |
| Comment-only body     | `func todo() {\n    # later\n}`            |
| Trailing comment      | `if ok { f() }  # note`                   |

Internally these are normalised by:

- `inlineBlockSemicolons` — inserts `;` before `}` when a compact
  block has a statement immediately before its close (for example,
  `func f() { return 1 }`, or `print(value)}` inside a block).
- `fillEmptyBlocks` — replaces `{ }` (or a body holding only
  comments) with `{ pass }` so a class or function with no body still
  parses against the grammar's `suite: "{" stmt+ "}"` rule. Interface
  bodies are left empty: `interface Marker { }` declares no methods.
- `collapseRunawaySemicolons` — collapses `;;;` to `;`.
- The auto-semicolon pass treats a leading `{` on the next line as
  a continuation of the current header (Allman braces) and skips
  inserting `;` after lines that close blocks.

`lamc fmt <file-or-dir>` canonicalises these shapes toward the project style:
compact block bodies are expanded, redundant blank lines are collapsed, and a
directory argument recursively formats every `.lam` file below it. `--stdout`
is intentionally file-only; use `--check` on files or directories in CI.
Lines inside an open bracket (the elements of a multi-line list / dict
literal, the arguments of a call spread over lines) are indented one level
per line that left brackets open, and a line starting with closing brackets
aligns with the line that opened them (`}, 0)` after a lambda body); an
argument starting with `{` / `[` / markup follows `(` without a space
(`res.json({"ok": true})`), a dict literal on its own line stays one
literal, a lambda body's `}` keeps what follows it (`})`), and a method
chain continued on the next lines (`.map(f)`) is indented one level under
its statement. Slices keep `:` tight (`s[:3]`, `x[1:n]`), type parameters
take a space after it (`func top[T: ordered]`), and keyword arguments and
keyword sub-patterns are written without spaces around `=`
(`sorted(words, reverse=true)`, `case Point(x=0)`) while typed parameter
defaults keep them (`name: str = "world"`). A keyword before `(` takes one
space (`if (a and b) or c {`, `not (x)`, `lambda (x: int) -> int: x`), and a
`{` after a conditional expression's `else` (`x if ok else {}`) is a literal
kept on its line. A sign after an operator (`??` included) or a keyword is
unary and sticks to its operand (`n ?? -1`, `x == -1`, `return -1`, `[-1]`,
`f(-1)`, `a if b else -1`; `n ?? - 1` is rewritten `n ?? -1`), a literal or
`(` after `??` keeps its space (`xs ?? []`, `n ?? (a + b)`), and the
postfix `?` stays a postfix (`r? - 1`, `f()?[0]`, `y?.name`). Raw Go inside `go! { }` is left byte for byte as written
(comments, spacing and indentation); only the `go! {` line follows the Lam
indentation. Formatting never changes the program: the test suite checks
that every formatted test case generates the same Go and that formatting is
idempotent over the test corpus, the standard library and the official
libraries.

---

## Accepted but unused grammar forms

The Lark grammar accepts a few compatibility or reserved forms that
do not currently participate in code generation. Treat these as
parse-compatible placeholders, not supported language features:

| Accepted form | Current compiler behavior | Supported spelling to use |
|---------------|---------------------------|---------------------------|
| `@decorator func f() { ... }` / `@decorator class C { ... }` | The decorator node is parsed, then rejected by the semantic checker because decorator semantics are not implemented yet. | Use explicit Lam keywords or ordinary wrapper/helper functions. |
| `@private func f() { ... }` | Rejected by the semantic checker so it cannot silently emit a public `F`. | `private func f() { ... }` |
| `nonlocal name` | Resolves the nearest unambiguous enclosing-function binding and validates outer writes before Go emission. | Use it when a nested function intentionally reassigns an outer local. |
| `list(xs)` / `dict(d)` / `tuple(xs)`, `list[int](xs)` | Parsed as calls, then rejected by the semantic checker (``Lam has no `list(...)` conversion``, ``Lam has no `list[...](...)` conversion``): Lam has no such conversions, and a parameterized container type is not callable (`set[int](xs)` too: write `s: set[int] = set(xs)`). | A literal or a comprehension (`[x for x in items]`, `{k: v for k, v in pairs}`, `(a, b)`); `reversed(xs)`, `sorted(xs)`, `xs[:]` and `set(xs)` already return new containers. |
| `print(a, end="")` / `print(a, b, sep="-")` | Rejected by the semantic checker (``print` takes no keyword arguments``); each `print` writes its arguments separated by spaces and ends the line. | Build the text first: an f-string or `"-".join(parts)`. |

Decorators are only parse-compatible on the same logical line as the
definition today, because the semicolon insertion pass may terminate a
standalone `@decorator` line before Lark sees the decorated form.

---

## Compiler diagnostics

Diagnostics come in two **severities** — borrowed straight from
Go's vocabulary:

- **Errors** abort the build. Anything that would later produce a
  Go compile error or a misleading runtime mistake belongs here.
- **Warnings** print to stderr but let transpilation proceed. They
  flag *advisory* issues you'd want to clean up, not correctness
  bugs.

The pipeline runs in three layers:

1. **Preprocessor** — the literal aliases `LAMMERGEIER.None` and
   `LAMMERGEIER.nil` are rewritten textually before parsing
   (they don't correspond to any Lam-level symbol). Every other
   `LAMMERGEIER.*` reference passes through untouched and is
   handled later by the dynamic dispatcher; see the
   [`LAMMERGEIER.*`](#lammergeier--stable-namespace-for-lam-visible-identifiers)
   section for the full lowering table.
2. **Parser** — Lark errors are line-tagged and printed with a
   three-line source snippet pointing at the offending token.
3. **Semantic checker** (runs on a successful parse) — emits both
   errors and warnings:
   - **Errors:** undefined names, duplicate class members,
     misplaced `return` / `break` / `continue`, `const` reassignment,
     missing/extra/unknown call arguments, typed collection element/key/value
     mismatches in declarations, reassignments, returns, call arguments,
     container writes and list helpers, and `LAMMERGEIER.<name>` typo
     detection across the user-defined namespace. Also: undefined names
     inside f-string slots (at the slot's line and column), unknown types in
     annotations and unknown base classes, non-`bool` conditions, constant
     division by zero, re-annotating an outer local with another type in an
     inner block, and untyped lambda parameters that nothing types (a
     stand-alone `sq = lambda x: x * x`, or `any` parameters of a
     `func(any) -> ...` callback) when the body needs a concrete type.
     Operations that need a concrete type on an `any` value (kind `any`,
     with the `as` / annotation / conversion / narrowing fix-its, see
     [Casts: `as`](#casts-as)) and statically impossible casts
     (`"a" as int`).
   - **Warnings:** unused top-level imports
     (`from lamX import Y` where `Y` is never referenced),
     unused function parameters
     (`func f(name, age)` where `age` is never used), unused locals
     declared in functions or block bodies, unused `catch` variables of
     `try`/`catch` and `do`/`catch` handlers, and project-level unused
     manifest dependencies (a
     `[dependencies]` entry in `lamlib.toml` that no `.lam` in
     the project tree imports). Lint checks (4.15): an assignment of a
     value to itself (`x = x`), an `elif` repeating an earlier condition of
     the chain, a comparison of an expression with itself (`n == n`; the NaN
     test `x != x` of a float is quiet), a `for` variable overwriting a
     parameter, a `private` function or method nothing in its module uses,
     an `async` call whose task is never awaited, a value alone on a line,
     and the security warnings: SQL built with an f-string or `+` from
     values that are not constants, at the call or in a local passed by
     name, also in `Where.add` / `addIf` / `addIn` clauses
     (`db.query(f"... '{name}'")`: pass values as `?` parameters), a command
     built from values for `Exec.run` / `runSilent` (split on spaces: use
     `Exec.command(name, [args])`), dynamic values in markup URL
     attributes, event handlers, `<script>` and `style` (stdlib.md,
     lamhtml), and `async` writes to shared collections.

     **What the SQL check trusts** (SQL the program writes): literals,
     numbers and booleans (also a call returning one), `None`, `const`s
     (also imported ones), a ternary of those (`op = "<" if desc else ">"`),
     an index into a constant table whatever the key (`Columns[field]`), the
     SQL of a lamdb builder (`where.sql()`), a call whose arguments are all
     constants (`SlotSql.epoch("t.at")`), `", ".join(parts)` of a constant
     list, and a local (also one of a loop body) whose every assignment and
     write (`append`, `extend`, `+=`, `parts[i] = v`) is one of those — so
     fragments built in a loop (`sets.append(f"{Columns[field]} = ?")`,
     `params.append("?")`, `["?" for _ in values]`) are quiet, and so is the
     loop variable of a constant collection. A parameter is not trusted: the
     checker does not see the callers. A column or table name chosen at run
     time goes through a constant table indexed by a key:

     ```lammergeier fragment
     const ApprovedColumns: dict[str, str] = {"ads": "a.approved", "shops": "s.approved"}

     func filterApproved(where: Where, table: str) {
         where.add(f"COALESCE({ApprovedColumns[table]}, false) = true")
     }
     ```

     **What the markup check trusts:** the sanitizers' output (also
     through a function whose every return is one), string literals,
     numbers, booleans, `None`, a static safe URL start, a ternary of
     trusted values, an index into a constant table of literals, the loop
     variable of a literal or constant collection, a local whose every
     assignment and write is trusted, and in `<script>` / `on*` handlers a
     `json` value (rendered as JSON with `<`, `>`, `&` escaped, as
     `Html.jsValue` does). See stdlib.md, lamhtml.

     An import is used when the module uses the name — also in a lambda's
     parameter or return annotation — or when another module of the
     program imports that name from it (a re-export); a package
     `__init__.lam` and a module made only of imports never warn. A lambda
     annotation naming a type no module of the program declares is an
     unknown-type error, as in a function signature.

   **Strict mode** makes the warnings errors: `lamc --strict` (any build,
   run or `lamc dev` command), `LAMC_STRICT=1`, or in `lamlib.toml`:

   ```toml
   [build]
   strict = true
   ```

   It covers the compiled file and every module of the project, not the
   stdlib or installed packages (`extlibs/`), whose warnings stay hidden.
   A module remembered as checked clean by a build without strict mode is
   checked again.
   A directory of the project given with `--extlibs` (`--extlibs lib`)
   is the project's own code and stays covered.

   A function with a return type whose every path raises needs no `return`.
   Definite-assignment tracking joins continuing `if`/`match`/`try`
   branches (a local assigned in the `try` body and in every continuing
   `catch` body, even with an annotation in each, is assigned afterwards),
   ignores paths that return or raise, keeps `with ... as`
   resources block-local, and checks nested-function/lambda captures at
   their definition point. Statically non-empty literal/range loops preserve
   body assignments only when no `break` or `continue` can skip them; empty,
   unknown, or early-exit loops remain conservative. The Go emitter hoists
   valid joined locals so accepted Lam flow also compiles with Go block scope.

   Call shapes come from the resolved Lam declaration, including stdlib
   and package methods whose implementation body uses `go!`. Direct,
   aliased, module-qualified, constructor, static-method, and inferred
   instance-method calls therefore share the same checks. Truly raw Go or
   dynamic `any` values remain conservative fallbacks.

   Declared return types are checked for method calls, ternaries,
   comprehensions, inferred generic/operator results, and propagated `?`
   payloads. Dropping a known non-void local/imported/static/inferred-instance
   call emits a warning; `Result` wording asks the caller to handle it
   or assign to `_`. A fluent builder step is not a dropped value: an instance
   method whose declared return type is the receiver's class or one of its
   bases (type arguments aside, not `Result`), such as
   `w.addIf(...)` or `form.file(...)`, may stand alone as a statement; static
   factories and other results still warn. `lamtest` assertions are meant
   to be statements too: `Test.assertTrue(...)`, `Test.assertEqual(...)`
   and the other `assert*` helpers (their `bool` says whether the check
   passed) and `Test.summary()` do not warn when their result is unused,
   however `Test` is imported (`from lamtest import Test as T`, `import
   lamtest`); a program's own class named `Test` still does. A `?` outside
   a compatible Result-returning target remains a warning because the
   documented dynamic fallback converts `Err` to panic.

   Skip with `--no-semantic-check` when chasing a transpiler bug,
   but it's on by default because it's cheap (&lt;50 ms) and catches
   whole classes of "compiles but doesn't link" failures upfront.

The Pythonic **leading-underscore** opt-out applies to every
"unused" warning: rename a parameter `age` to `_age` (or just `_`)
to mark it as deliberately unused, and the warning disappears. The
same convention works for `for _ in xs`, `with file as _f`,
`catch SomeError as _e`, and `do { ... } catch _err { ... }`.

Unused **locals** follow the same warn-don't-error contract. The
semantic checker emits ``warning: unused local `name` `` for locals
declared in a function or block body and never read. Go normally
rejects those locals with a hard `declared and not used` error
pointing at generated code, so the transpiler also emits defensive
`_ = name` lines inside the affected scope. That keeps Go happy
while Lam still tells the author what to clean up. Prefix the name
with `_` to mark the unused local as intentional. `catch` variables
behave the same way (``warning: unused catch variable `err` ``);
mentioning a name inside a string literal does not count as using it.

The user-name resolver runs at go-block emit time, after the AST
walk has populated the symbol table, so `LAMMERGEIER.<userName>`
participates in did-you-mean suggestions alongside the static
aliases. See the
[`LAMMERGEIER.*`](#lammergeier--stable-namespace-for-lam-visible-identifiers)
section for the full lowering table.

The **language server** (`python -m compiler.lsp`) emits both parse
errors and semantic-checker findings as
`textDocument/publishDiagnostics` messages, so the same checks
(errors *and* warnings, mapped to LSP severities 1 and 2) appear
live in the editor's gutter while you type.

---

## Build performance

`lamc` aims to keep cold builds in the &lt;1 s range for typical
single-file programs:

- Library transpilation runs in parallel via a thread pool.
- The Lark parser is built once per process *and* persisted to disk
  (`~/.cache/lammergeier/parsers/<digest>.bin`) so the next process
  loads it in tens of milliseconds instead of rebuilding the LALR
  tables.
- Library outputs are content-addressed and reused across builds.
- The semantic check of every imported module shares the build's parsed
  trees; a module that checks clean is recorded by its content and its
  imports' content, so a rebuild only re-checks the modules that changed
  or import a changed module.
- `go mod tidy` runs only inside an isolated tmpdir, so it never
  touches the user's checkout.

Profile a build with `--verbose` to see which stage dominates.
