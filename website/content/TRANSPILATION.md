# Lammergeier → Go transpilation rules

This document describes, for each Lammergeier (`.lam`) construct, the Go code
that the compiler emits. It is the authoritative reference for anyone who
wants to:

- Understand what a snippet compiles to without running the pipeline.
- Write stdlib modules that call through to specific Go APIs.
- Debug a build that produced invalid Go.

The compiler lives under `compiler/` and is written in Lammergeier (a Lam
project built into `build/lamc` by `sh scripts/build-compiler.sh`). The
transpiler is `GoTranspiler` in `compiler/transpiler.lam`, the last of the
chained parts `compiler/transpiler_part1.lam` .. `transpiler_part11.lam`
over the shared state of `compiler/transpiler_state.lam`; each part ports
one or more visitor mixins of the former Python compiler (its header comment
says which): part 1 the `GoTranspiler` methods themselves, parts 2–5 the
expressions, parts 6–7 the statements, part 8 the helpers, part 9 the
definitions, markup values, narrowing and `None` checks, part 10 the
generators and generic calls, part 11 `match` patterns and subtyping. The
semantic checker is `SemanticChecker` in `compiler/semantic.lam`, chained
the same way over `semantic_part1.lam` .. `semantic_part6.lam` and
`semantic_state.lam`.

Internal names quoted below are those of the Python compiler the Lam
modules port: a Python `_snake_case` method or field is the Lam `camelCase`
member of the same part (`_typed_value_to_go` is `typedValueToGo`,
`declared_vars` is `declaredVars`); module-level constants keep their names.

## Pipeline overview

1. **Preprocessor** (`compiler/preprocessor.lam`) pulls `go! { ... }`, `go! :`
   and inline `go!(expr)` blocks out of the source. Each block is replaced
   with a placeholder call (`__go_block__("N")` / `__go_inline__("N")`),
   and the raw Go source is stored in a side table keyed by `N`.
2. **Parser** – `lammergeier.lark` (read at run time) feeds the Lark port
   (`compiler/lark/`, LALR only) to produce a parse tree over the
   preprocessed source.
   The **semantic checker** (`compiler/semantic*.lam`) then checks the
   compiled file and, once the import graph is known, every imported module
   (project, `extlibs`, stdlib), each with the metadata of its own imports
   (`_imported_call_metadata`, sharing parsed trees and class tables across
   the build through `ProgramCheckCache`); a module that checks clean is
   cached by content (its own and its imports').
3. **Transpiler** walks the tree and emits Go. Go blocks are re-inserted
   verbatim in place of their placeholders.
4. **Formatter + compiler** (`go fmt` + `go build`) produce the final
   binary.

Around these steps the driver (`compiler/lammergeier.lam`: the CLI
dispatch, the front end and the semantic stage) walks the import graph from
the compiled file (`compiler/build_imports.lam`), then the build half
(`BuildPipeline` in `compiler/build_pipeline.lam`) runs: semantic checks of
the imported modules, namespace plans (`compiler/namespacing.lam`), the
metadata harvest of every library (two passes: declared types, then
signatures), the library transpiles with the program metadata injected, the
main transpile, the link check, `go mod` and `go build`. The per-module
steps are cached by content:

| Step | Cache (under `LAMC_CACHE_DIR`) |
|------|------|
| preprocess + parse (`compiler/preprocess.lam`, `compiler/lark/`) | none: every module is parsed on each build (the parser tables are cached in `parsers/`) |
| semantic check of an imported module | `checks/`: clean checks |
| metadata harvest (`compiler/harvest.lam`) | `harvest/` |
| library transpile (`compiler/lib_transpile.lam`) | `<xx>/<key>.json` |
| `go build` (`compiler/gobuild.lam`) | `gobuild/`: the program's Go work directory |

A large build shares the per-module work with build worker processes
(`--workers N`, default `LAMC_WORKERS`, else the CPU count, at most 8): right
after the import walk, `N` copies of `lamc` (`--build-worker`, an internal
flag) compile the same program, check their share of the imported modules
without a clean check in the cache, then transpile their share of the
libraries, and leave the results in the cache; the `lamc` process then
continues in module order and finds them there (library transpiles still
missing after the harvest, e.g. with `--no-semantic-check`, get a second
round of workers). A build without the cache (`--no-cache`) hands the results
over through a private cache deleted afterwards. A build with little work
(fewer than eight modules, or less than 512 KB of sources to check and
transpile; `LAMC_WORKERS_MIN_BYTES` overrides the size) stays in the `lamc`
process, and a worker that fails leaves its share to it. The generated Go, warnings and errors (the first syntax error in module
order) are the same with or without the cache and for every `--workers`
value (`tests/tests/test_parallel_build.py`). `--timings` reports the time
per phase (`preprocess`, `parse`, `semantic`, `transpile`, `workers`: the
wait for the build workers, `go_mod`, `go_build`, `total`).

## Source maps

Every statement the transpiler visits emits a Go `//line` pragma pointing
back at the owning `.lam` source file and line. The effect:

- `go build` errors are printed with the `.lam:N` position, which the
  driver (`compiler/build_pipeline.lam`) unwraps into the familiar
  `line N: <message>` report with surrounding source context.
- Runtime panics include the `.lam:N` position in the goroutine trace
  (e.g. `main.main() /path/to/foo.lam:3 +0x17`).
- Multi-line IIFE expansions (list comprehensions) stay pinned: each
  internal Go line carries the same `//line` directive so errors deep
  inside a comprehension still report the comprehension's own source
  line, not a drifted line further down the file.

Library modules are mapped with their own paths, so an error triggered
inside `helper.lam` is printed as `helper.lam:2: ...` instead of being
attributed to the importing main file.

Multi-line parenthesised expressions currently pin to the *first* line
of the expression (where Lark records the statement position). A future
pass may tighten this to the exact argument line.

The parse preprocessor keeps every statement on its source line: brace-less
blocks (`if x print(...)`) are braced on the same line, dictionary
destructuring expands to `;`-separated assignments on its line, and a
multi-line triple-quoted string collapsed to one line is followed by the
newlines it swallowed. Parser, semantic and Go positions therefore all use
the user's line numbers.

## Library cache

Transpiling each `.lam` library (parse, AST walk, emit Go, strip `main`,
collect metadata) is the most expensive phase of a cold build. The
compiler caches that work on disk in a content-addressed store so
warm builds skip the whole pipeline for every unchanged library.

- **Key** is `sha256(compiler_version || lib_content || context)`. The
  `compiler_version` component is itself a digest of the running `lamc`
  executable (`CompilerIdentity` in `compiler/cache.lam`), so rebuilding
  the compiler after a change to its sources transparently busts every
  cached entry. The grammar, read at run time, is not part of it: run
  `lamc cache clear` after editing `lammergeier.lark`. The context is
  a digest of the program metadata injected into the library's
  transpiler (every library's classes, signatures, defaults, overloads,
  field types, the class hierarchy), its namespace plan, its module-init
  name, the base tables below, the Go module name and the stdlib path.
- **Value** is a JSON blob with the emitted Go source plus the
  metadata tables (`_class_names`, `_static_methods`, `_static_vars`,
  `_func_defaults`, `_func_param_counts`, `_overload_variants`, …) that the
  main-file transpiler re-injects before walking the user's code. A table
  is stored as a delta (`compiler/lib_results.lam`) against the *base*: the
  program metadata injected into every library's transpiler. Stored whole,
  every entry repeated the whole program's metadata (megabytes each for a
  large application), which every warm build decoded and merged once per
  library; the deltas are merged into the same tables, in the same key
  order, in time proportional to their size.
- **Location** is `$XDG_CACHE_HOME/lammergeier/libs/` by default,
  overridable with `LAMC_CACHE_DIR`.

The parser tables are cached under `parsers/`, keyed by a digest of the
grammar (`Parsers.create()` in `compiler/lammergeier.lam`), so the first
run after a grammar change builds and stores new tables.

Default parameter values are lowered to their Go source strings before
caching — the in-memory representation uses Lark `Tree` nodes which
aren't JSON-serialisable. `_fill_default_args` accepts either shape so
the on-the-fly and cached paths converge.

Raw `go! { ... }` blocks were originally assumed uncacheable because
their placeholder ids are build-local, but the transpiler inlines each
block's raw Go source at emit time — the cached `go_src` is therefore
self-contained and safe to reuse.

Because the key is content-only, two identical copies of a library at
different paths (for example a vendored `extlibs/` copy and its source
checkout) share one entry. On a cache hit the compiler rewrites the
entry's `//line` directives to the file actually being compiled, so Go
errors and diagnostics always point at the current copy.

CLI flags:

- `--no-cache` bypasses the cache for a single build (useful when
  debugging a library the compiler just miscompiled into the cache);
  it also builds in a temporary Go work directory.
- `--clear-cache` (or `lamc cache clear`) deletes every cached entry
  (and the Go work directories) and exits.
- `lamc cache info` prints the size per kind of entry; `lamc cache prune
  [--max-size SIZE]` trims the cache now.

Size cap (`compiler/cache_prune.lam`): content-addressed entries are never
rewritten in place, so the cache directory is capped at
`LAMC_CACHE_MAX_SIZE` (default `2GB`, `0` = unlimited). An entry's
modification time is its last use (set when written and again on every
hit; a Go work directory when a build takes it). After a build that used
the cache, at most once per 10 minutes per cache directory (the
`.lamc-prune-stamp` file; one pruning process at a time), entries are
removed oldest use first down to 80% of the cap. The pruner only removes
files and directories of the compiler's own kinds and name shapes (hex
keys) under the cache directory, never follows symbolic links, skips
temporary files younger than 10 minutes (a build is writing them; older
ones are removed) and Go work directories whose lock another build holds.
Scanning 50,000 entries takes about 0.3 s; a build that does not prune
pays only the touches of its hits (about 2 ms for 700 entries).

## Generics

Lam type parameters lower straight to Go 1.18 generics:

| Lam                                                         | Go                                                                   |
|-------------------------------------------------------------|----------------------------------------------------------------------|
| `func foo[T](x: T) -> T`                                    | `func Foo[T any](x T) T`                                             |
| `func foo[T: ordered](a: T, b: T)`                          | `func Foo[T ~int \| ~int64 \| ~float64 \| ~string](a T, b T)`        |
| `class Box[T] { ... }`                                      | `type Box[T any] struct { ... }`                                     |
| method of `Box[T]`                                          | `func (s *Box[T]) Method(...)`                                       |
| auto-constructor for `Box[T]`                               | `func NewBox[T any]() *Box[T] { return &Box[T]{} }`                  |
| `Box[int](x)` at call site                                  | `NewBox[int](x)`                                                     |
| static method of `Box[T]`                                   | `func Box_method[T any](...)` — class's T is threaded through        |
| `func map[U](self, fn: func(T) -> U) -> Box[U]` on `Box[T]` | `func Box_Map[T any, U any](s *Box[T], fn func(T) U) *Box[U]`        |
| `b.map(lambda x: x * 2)` with `b: Box[int]`                 | `Box_Map(b, func(x int) int { return x * 2 })`                       |
| nested `func id[T](x: T) -> T`                              | hoisted helper `func __lam_nested_N_id[T any](x T) T`                |

The transpiler tracks generic classes in `_generic_classes` (class → Go
clause) and the set of type-parameter names currently in lexical scope
in `_generic_names`. The field-collection pass registers class-level
clauses early so init-parameter and field types can reference `T`
before the class body is visited; the visit pass saves/restores
`_generic_names` per function and per class so sibling generics don't
collide. `_type_expr_to_go` treats an in-scope `T` as a literal
identifier rather than an unknown user class.

Generic-constructor call sites (`Pair[int, str](a, b)`) parse as
`funccall(getitem(Pair, <types>), args)`. The call-site visitor
intercepts that shape and emits `NewPair[int, string](a, b)` directly
rather than letting the naive expression lowering drop commas.

Generic nested functions cannot lower to Go function literals because
Go does not permit type parameters on anonymous functions. The
transpiler therefore hoists each nested generic helper to a generated
top-level Go function named `__lam_nested_<n>_<name>`. Any typed locals
captured from the enclosing Lam function become hidden leading
parameters at the Go call site, while Lam code keeps using normal nested
syntax:

```lam
func main() {
    offset: int = 3
    func addOffset[T: int](x: T) -> int {
        return int(x) + offset
    }
    print(addOffset[int](7))
}
# Output:
# 10
```

```go
func __lam_nested_1_addOffset[T int](offset int, x T) int {
    return int(x) + offset
}
```

Calls with explicit type arguments (`addOffset[int](7)`) and calls where
Go can infer type arguments (`id(7)`) are both supported. The arguments of a
call are lowered with the helper's own type parameters bound from them
(`_generic_call_subst` over the nested function's parameter key, or the
explicit type arguments), so `pick(["a"], 0)` passes `[]string{"a"}`
rather than a `[]T{...}` that does not exist at the call site.

### Methods with their own type parameters

Go methods cannot declare type parameters, so a Lam method that does
(`func map[U](self, ...)`, on a generic class or not) lowers to a
package-level generic function named `<Class>_<Method>` whose clause is
the class's parameters followed by the method's, with the receiver as
the first parameter (named `s`, like a method receiver, so `go!` blocks
and `self` rewrites are unchanged). `_generic_instance_methods` records
these methods (also for imported classes, through the library metadata),
and a call `recv.map(f)` becomes `Box_Map(recv, f)`; a receiver whose
class inherits the method passes its embedded parent
(`Box_Map(ib.Box, f)` for `class IntBox(Box[int])`). Such methods are not
part of the virtual-dispatch interfaces; the semantic checker rejects an
override.

### Call-site type-argument inference

A lambda argument lowers to a Go function literal, which must spell its
parameter and result types; Go infers type arguments *from* such a
literal but never types the literal itself. `GenericCallMixin`
(`compiler/transpiler_part10.lam`) therefore binds a generic callee's type
parameters at each call, on the Go spelling of the declared parameter
types and in Go's order: the receiver's type arguments (`*Iter[int]` gives
`T = int`; the in-scope `T` for `self`; the bound arguments of a generic
base for a subclass), typed arguments, untyped literals, then lambdas and
function references, typed with what is already bound — the lambda body's
type binds the rest (`func(T) U` with `T = int` and `x * x` gives
`U = int`). The bindings substitute the parameter types the arguments are
lowered with (`_call_type_subst`), so lambdas come out concrete
(`func(x int) int`); an unresolved parameter falls back to `interface{}`
(what Go would then infer). The same bindings give the call's result type
(`_generic_method_returns` keeps each generic method's Go result spelled
with its parameters), so chains such as
`Iter.range_(0, 9).filter(f).map(g).toList()` keep their types for the next
link, `Result[T]` payloads (`it.first().unwrap()`) and inferred locals.
The Go call itself still relies on Go's inference, except for a static
method whose parameter no argument determines (`Iter.repeat(None, 2)`
emits `Iter_repeat[interface{}](nil, 2)`) and a type parameter that only
appears inside a tuple type: tuples lower to `[]interface{}`, so `K` / `V`
of `pairs: list[tuple[K, V]]` are absent from the Go signature. They are
bound from the Lam types of the parameters and arguments
(`_func_param_lam_types`, `_lam_generic_call_subst`) and spelled at the
call (`toDict(pairs)` with `pairs: list[tuple[str, int]]` emits
`ToDict[string, int](pairs)`; generic methods in the order of
`_method_generic_order`). `Result[T]` lowers to the non-generic `*Result`,
so a `T` that only appears inside it is bound the same way:
`_func_param_lam_types` / `_func_return_lam_types` keep the Lam signatures
of every callable (imported modules included), and a lambda argument
contributes its annotations (`_lambda_lam_type`: `lambda (tx: Conn) ->
Result[int]: ...` is `func(Conn) -> Result[int]`; an expression lambda
without a result annotation takes the declared result of the
non-generic function, nested function, static method or receiver method its
body calls, `_lambda_body_call_lam_type`: `lambda tx: addItem(tx, "d")` is
`func(any) -> Result[int]`), a function, nested function (its signature is
kept under its `<nested>.<name>` key while it is in scope) or static
method passed by name its signature (`_func_ref_lam_type`), unified through
`Result`, `list`, `dict`, unions and function types
(`inTx(c, countRows)` emits `InTx[int](c, CountRows)`). When the arguments
leave a parameter unbound, the type the call's value must have binds it
(`_call_result_lam`, for that call only): the annotated variable it
initializes (`_expected_value_lam`), and, recorded per call node in
`_expected_call_lams`, the declared result of the function or lambda
returning it (`_collect_expected_return_calls`, also an expression
lambda's body), the declared Lam type of the parameter it is passed to
(`_note_arg_expected_lams`, with the call's own type arguments applied)
and of the field it is assigned to (`_field_lam_types`, imported classes'
in `_external_field_lam_types`). A list / set / dict literal in one of those
positions passes its item type on to the calls among its elements / values,
recursively (`_note_expected_item_lams`), and the item argument of `append`,
`insert`, `extend` (the list type) and set `add`, like the value of
`d[k] = v` / `xs[i] = v`, expects the receiver's item type
(`_note_expected_go_item`, from the receiver's recorded Lam type or its Go
item type): `xs: list[Box[int]] = [Box([])]` and `xs.append(Box([]))` emit
`NewBox([]int{})`. `r: Result[int] = make()` and `return
make()` in a `-> Result[int]` function emit `Make[int]()`, `n: int =
make()?` expects a `Result[int]`, `take(none())` with `take(xs:
list[str])` emits `Take(None[string]())`. A generic constructor's result
is `Box[T]`: an empty `[]` / `{}` argument binds nothing before the
expected type does (`c: Box[int] = Box([])` emits `NewBox([]int{})`), and
type parameters no constructor parameter mentions are spelled
(`NewReg[int]()`). Parameter defaults are lowered
with the same bindings, or with explicit type arguments bound in the
declared order (`_func_generic_order`): `firstOf[str]()` with `xs: list[T]
= []` emits `FirstOf[string]([]string{})`, `merge(xs)` with `extra:
list[T] = []` and `xs: list[int]` emits `Merge(xs, []int{})`. A call no
argument binds is rejected by the semantic checker (it would need a Go
`[]T{}` outside the function).

Builtins passed as function values (`it.map(len)`, `xs.map(str)`) are
not Go values; where a `func(P) R` is expected they become
`func(_lamArg P) R { return len(_lamArg) }`.

## Go dependency pins

Project manifests can declare Go module pins in `[go-deps]`, and
installed libraries can contribute resolved pins through
`lamlib.lock.toml`. The compiler also knows about Go modules used by the
standard library, but it only seeds pins for the stdlib modules actually
reached by the Lam import graph. Importing a lightweight core module
such as `lamstrings` therefore does not pre-populate `go.mod` with
unrelated data, database, cache, or protobuf dependencies.

Manifest and lockfile pins still take precedence over stdlib defaults.
After the compiler writes the initial `go.mod`, Go's normal module
selection and `go mod tidy` decide the final transitive set.
If `go mod tidy` cannot resolve those modules, Lammergeier stops at
module resolution and prints the Go diagnostic as a compiler error instead of
continuing to a later, misleading `go build` failure.

This failure path is tested without relying on live network state by
monkeypatching the driver-level `go mod tidy` subprocess. The contract is that
`go build` is not attempted after a module-resolution failure, and the user
still sees the underlying Go diagnostic under Lammergeier's
`Go module resolution failed` heading.

## Naming

| Lam identifier            | Go identifier            | Notes                                   |
|---------------------------|--------------------------|-----------------------------------------|
| `my_func` (top-level)     | `My_func`                | Title-cased first letter; rest verbatim.|
| `_helper`                 | `_helper`                | Leading underscore kept, no rename.     |
| `init` / `__init__`       | `Init` / `NewX`          | `init` is preferred; both constructors become `NewClass` (`NewClass__ctor` when `NewClass` names another definition). |
| `__str__`, `__repr__`     | `String`                 | Satisfies `fmt.Stringer`.               |
| Other dunder ops          | `Add`, `Sub`, `Eq`, ...  | See `DUNDER_OPS` in `constants.lam`.    |
| `self`                    | `s`                      | Fixed receiver name in all methods.     |
| `Class` / `Class.method`  | `Class` / `Method`       | Methods are public unless prefixed `_`. |
| `private func foo()`      | `foo`                    | Go unexported (lowercase initial).      |

Classes always become pointer receivers: a constructor returns `*Class`, and
methods are defined on `(s *Class)`.

Preferred Go names stay unchanged. If casing, a class/function boundary,
operator lowering, a field/method pair, a static namespace, or an overload
wrapper would reuse an emitted symbol, the later deterministic entry receives
a readable `__lamN` suffix. For example, `userID` / `UserID` become `UserID` /
`UserID__lam2`, while colliding `value` / `Value` fields become `Value__lam2` /
`Value`. Calls, constructors, inheritance, operator dispatch, and
`LAMMERGEIER.*` all consult the same mapping.

When a Lam class value is recovered from an `any` field, such as
`e: Error = result.error`, the transpiler emits a Go type assertion
(`result.Error.(*Error)`). The assertion is skipped for fields already known to
have the exact pointer type, so passing `self.retryPolicy: RetryPolicy` into a
constructor remains a direct `s.RetryPolicy` value rather than an invalid
double assertion.

Go-only keywords may be used as Lam names. Declarations that naturally become
non-keywords keep their preferred mapping (`func select()` → `Select`, static
`switch` → `Query_switch`); raw lexical bindings receive a readable `__lam`
suffix (`chan` → `chan__lam`, private `select` → `select__lam`). Parameters,
locals, destructuring/loop/comprehension targets, catch/with bindings, and
compiler-prefix-looking names all route through this binding map.

A local named like a Go package is the local (`http.header(...)` on
`http: HttpRequestOptions` calls its method, `log.info(...)` on a
`log: Logger`). The packages the compiler's lowerings import themselves
(`COMPILER_GO_PACKAGES`: `fmt`, `strings`, `strconv`, `math`, `sort`,
`reflect`, `slices`, `maps`, `os`, `runtime`, `bufio`) would be hidden by such
a local in the generated function, so those bindings also get the `__lam`
suffix (`strings` → `strings__lam`), inside `go!` code of the same scope too.
The per-name type tables store both spellings of a renamed binding.

## Types

| Lam              | Go                          |
|------------------|-----------------------------|
| `int`, `int8`…   | `int`, `int8`…              |
| `uint`, `uint8`… | `uint`, `uint8`…            |
| `float`          | `float64`                   |
| `float32`        | `float32`                   |
| `str`, `string`  | `string`                    |
| `bool`           | `bool`                      |
| `byte`, `rune`   | `byte`, `rune`              |
| `bytes`          | `[]byte`                    |
| `None`           | (empty; implies void/`nil`) |
| `any`, `object`  | `interface{}`               |
| `error`          | `error`                     |
| `list[T]`        | `[]T`                       |
| `dict[K, V]`     | `map[K]V`                   |
| `set[T]`         | `map[T]bool`                |
| `json`           | `LamJSON` (canonical recursive JSON wrapper) |
| `Result[T]`      | `*Result` (payload metadata is compile-time only) |
| `T \| None`      | `T` (pointer if applicable) |
| `Callable[[A], B]` / `func(A) -> B` | `func(A) B` |

`list`, `dict` and `set` without type arguments default to
`[]interface{}`, `map[string]interface{}` and `map[interface{}]bool`
respectively. See `TYPE_MAP` in `compiler/constants.lam`.

`None` lowers to the Go zero value of a reference type: `nil` for a class
pointer, an interface, `any`, a function; `LamHTML{}` / `LamXML{}` (no
fragment, `h.lamIsNone()`) for `html` / `xml`; a JSON null for `json`.
`return None` in a `-> T` of generic code is `lamNoneOf[T]()`: that zero
value for a reference type argument, a `TypeError` for a value type. Value
types have no `None` (`optional[T]` / `Option[T]` were removed in 4.12, a
semantic error).

### `None` at run time

A member of a class reference or an interface value that may be `None` goes
through a small generic helper Go inlines, which raises `AttributeError:
None has no attribute 'name'` (a `*lamNoneError` panic: `catch
AttributeError` matches it through its `lamExcKind()`; a `do` / `catch`
closure recovers nothing, so it goes on to the enclosing `try`):

| Lam | Go |
|---|---|
| `u.name`, `u.name = v`, `u.greet()` (`u` a class reference) | `lamNN(u, "name").Name`, `lamNN(u, "greet").Greet()` |
| `n.title()` (`n` an interface value) | `lamNNI(n, "title").Title()` |
| `self.name`, `User().name`, `c.add(1)` with `c` only assigned constructor calls, `u.name` inside `if u != None` / after `if u == None { return }` / in `u != None and u.ok` / after `isinstance(u, T)` | `s.Name`, `NewUser().Name`, `c.Add(1)`, `u.Name` (no check) |
| `while n != None { sum += n.value; n = n.next }` (the body rebinds `n`) | `sum += n.Value; n = n.Next`: every iteration starts with the test holding, so the statements before the first rebinding of `n` (simple statements one by one, stopping at a guard `if` or any statement touching `n`) and the right side of a plain `n = value` doing it skip the check; after it, and in lambdas, it stays (`_visit_while_body`) |
| `s: str = v` (`v: any`), `n: int = load()?`, `name: str = row["name"]`, a JSON null into a `str` | `lamAs[string](v, "a str")`: the value, `TypeError: None is not a str` for `None`, Go's assertion error for another type |
| `u: User = v` (`v: any`), `h: html = load()?` | `lamAsNil[*User](v)` / `lamAsNil[LamHTML](...)`: `None` is the zero value |
| `load()? ?? "none"` | `func() string { if __lamL := __q1.Value; __lamL != nil { return lamAs[string](__lamL, "a str") }; return "none" }()` (the raw payload) |
| `h ?? fallback` (`html`) | `func() LamHTML { if __lamL := h; !__lamL.lamIsNone() { return __lamL }; return fallback }()` |

The helpers (`_NONE_RUNTIME_GO` in `compiler/transpiler_state.lam`) are emitted
once in the main file when some module uses them; the panics sit in
`//go:noinline` functions so the checks stay within Go's inlining budget
(a nil test and a branch).

An item of type `any` or whose type is unknown makes an unannotated
literal's items `any` (`[anyv(1), 2]` is `[]interface{}{...}`, `{"a":
anyv(1), "b": 2}` a `map[string]interface{}`): the semantic checker gives
it `list[any]` (`_has_untyped_item`) and the lowering does not take the
other items' type (`_literal_item_go_type` consults the item's value type,
then its expression type). An annotation still decides the type.

An unannotated literal whose items are instances of different non-generic
classes takes their least common ancestor (`_hier_common_base_go_type`,
over the program-wide hierarchy) as its item type, both in the semantic
checker (`_common_class_base`, which also types the ternary of two such
classes) and in the lowering: `for s in [Square(), Shape()]` ranges over
`[]*Shape{NewSquare()._lamUp_Shape(), NewShape()}`, `{"a": Square(), "b":
Shape()}` is a `map[string]*Shape`, and `s = Square() if c else Shape()`
declares `s` as a `*Shape`. Without a common base the items stay
`interface{}` and the checker rejects member access on them (it records the
literal in `_mixed_class_literals` and the loop variables / locals taken
from it).

### `any` to a concrete type

`_typed_value_to_go` converts every statically `interface{}` value where a
concrete Go type is expected through one helper, `_dynamic_to_go` (the
conversion `unwrap()` of an untyped `Result` uses,
`_result_payload_assert_go`). `_is_dynamic_any_value` recognises an `any`
name, an element of a `[]interface{}` / `map[K]interface{}`, a field whose
Go type is `interface{}` (`r.Value`) and a call of a callable declared
`-> any` (`_call_returns_any`: functions and nested functions, function-typed
locals including an untyped lambda's `func(interface{}) interface{}`,
methods and static methods (inherited ones too), and generic results whose
type parameter is bound to `interface{}`). The lowering is a plain checked
assertion for scalars and interfaces (`interface{}(Anyv(3)).(int)`), and a
small converter for a `float64` (an `int` widens), a class with subclasses
(`_lamUp_<Base>()` on a subclass instance; `nil` passes), a pointer
(`nil` passes) and typed slices / string-keyed maps (element by element).
A failed assertion is a Go runtime `interface conversion` panic, which
`catch` classifies as `TypeError`.

### Inline casts (`expr as T`)

The grammar's `cast_expr` sits between `term` and `factor` (`?term:
cast_expr (_mul_op cast_expr)*`, `?cast_expr: factor | cast_expr "as"
cast_type`), so `as` binds tighter than the binary operators and looser
than unary operators, `**` and postfix forms; the target is aliased to a
regular `type_expr` / `type_union` node. `catch_clause` and `with_item`
take an `atom_expr` before their binding `as`, so the LALR shift reads
`catch E as e` as a binding (the one added shift/reduce resolution, on
`AS` after `atom_expr`).

`_cast_expr_to_go` lowers a cast through `_typed_value_to_go(value,
T_go)`, the choke point of annotated assignments, so every conversion is
the one `value: T = expr` performs: `interface{}(row["n"]).(int)` from an
`any`, the int-widening converter for `float64`, the element-by-element
conversion for typed slices / maps, `float64(n)` for a static int,
`sq._lamUp_Shape()` for an upcast, the `_lamDyn()` view for `as any` of a
subclassed class. Two cases are added: a value whose Go type the lowering
cannot see (a comprehension variable over a `list[any]`; the semantic
checker accepted the cast) goes through `_dynamic_to_go`, and a downcast of
a base-class or interface value to a class (`_cast_downcast_to_go`) asserts
the most-derived object to the `_lamIs_<C>` interface:

```go
func(v interface{}) *Square { if v == nil { return nil }; return v.(interface{ _lamIs_Square() *Square })._lamIs_Square() }(s._lamDyn())
```

(a plain `v.(*C)` for a class nobody subclasses). Every form is a Go
primary expression; an identity cast of an operator expression is
parenthesised, so `row["n"] as int + 1` and `(n + 1) as int * 2` need no
further grouping. `_expr_go_type_hint`, `_infer_type_from_value` and
`_infer_receiver_class` return the cast's type, so `(v as User).greet()`
dispatches like a typed receiver.

The semantic checker (its `any` checks, `compiler/semantic_part6.lam`) types `cast_expr` as
`T`, rejects statically impossible casts, and reports operations that need
a concrete type on declared `any` operands (kind `any`) before emission;
they used to reach `go build` as `interface{}` errors.

### Typed collection contexts

Anonymous collection literals and comprehensions have a broad fallback when no
expected type is available: lists become `[]interface{}`, dicts become
`map[K]interface{}` or `map[string]interface{}`, and sets become
`map[interface{}]bool`. When an enclosing Lam construct supplies a type, the
transpiler lowers the literal recursively to that exact Go shape instead.

Typed contexts include annotated declarations, returns, reassignments, indexed
container writes, slice replacement, default arguments, function/method/static
method/constructor call arguments, variadic splats, explicit lambda returns,
and list helpers such as `map`, `pop`, and `sorted`.

```lam fragment
func sum(values: list[int]) -> int { ... }
func size(ids: set[int]) -> int { return len(ids) }

sum([4, 8, 15])           # []int{4, 8, 15}
size({1, 2, 2})           # map[int]bool built by an IIFE
rows[0:1] = [[6, 8]]      # replacement is lowered as [][]int
```

Set values remain Lam sets even though they lower to Go maps. User code should
test `value in ids`; `ids[value]` is rejected by semantic analysis instead of
leaking a Go map-indexing detail. Set methods are map operations
(`ids.add(x)` → `ids[x] = true`, `discard` → `delete(ids, x)`, `contains` →
`ids[x]`, `remove` panics with a `KeyError` when the key is missing), `set()`
is the expected map type's empty literal, and `a | b`, `a & b`, `a - b` call
a small closure building a fresh map (`func(l, r map[int]bool) map[int]bool
{ out := ...; for k := range l { ... }; return out }(a, b)`); `a |= b` assigns
its result back.

The semantic checker reports incompatible element/key/value types in those
contexts before Go is invoked; the transpiler still applies the contextual
lowering when semantic checking is disabled so valid Lam source does not fall
through into invalid Go.

The incremental typed IR records those contexts as `TypedExpr.expected_type`
for annotated initializers, const initializers, and typed reassignments. The
current Go emitter still returns strings, but the tested contract is that any
site with a known target type reaches `_typed_value_to_go` rather than lowering
the value directly through `_expr_to_go`. The unit gate has a static
`test_lowering_contracts.py` check for these choke points and generated-Go
contract tests for the cases most likely to regress: anonymous collection call
arguments, contextual `?` unboxing, and class-pointer argument passing.

### `bytes` lowering

`bytes` is a Go `[]byte`. `bytes(text)` is `[]byte(text)`, `bytes(data)` a
copy (`append([]byte{}, data...)`), `bytes(codes)` and an `any` argument a
small converting closure; `str(data)`, `print(data)` and f-string slots are
`string(data)`. Where a byte is expected (an element of a `bytes` literal or
comprehension), an `int` expression goes through a checked conversion
(`func(_v int) byte { if _v < 0 || _v > 255 { panic("ValueError: ...") };
return byte(_v) }(x)`); int constants stay constants. Slicing and `+` reuse
the typed slice lowering (a fresh slice for `+`), `==` is `slices.Equal`,
`x in data` is `slices.Contains` for a byte value (false outside 0..255) and
`strings.Contains(string(data), string(sub))` for a sub-sequence.

### `str` by character

A `str` is a Go `string` (UTF-8) indexed, sliced and measured by
character (code point), like Python, through helpers the main file defines
when some module uses them (`_STR_RUNTIME_GO` in `compiler/transpiler_state.lam`,
libraries' Go joining the same package):

| Lam | Go |
|---|---|
| `len(s)` | `lamStrLen(s)` |
| `s[i]`, `s[-1]` | `lamStrAt(s, i)`, `lamStrAt(s, -1)` (a one-character `string`); `s[len(s) - k]` of a side-effect-free `s` is `lamStrAt(s, -k)` |
| `s[a:b]`, `s[:b]`, `s[a:]`, `s[:]` | `lamStrSlice(s, a, b)`, `lamStrSlice(s, 0, b)`, `lamStrFrom(s, a)`, `s` |
| `s[a:b:c]` | `lamStrStep(s, a, b, c, aGiven, bGiven)` |
| `ord(c)`, `chr(n)` | `lamOrd(c)`, `lamChr(n)` |
| `sorted(s)` | the characters as a `[]string`, sorted |

The leading ASCII run of a string is byte-indexed as is (its bytes are its
characters). A string of up to 64 bytes is checked (32, then 8 bytes at a time) and
walked past that run (`for range`; `utf8.DecodeLastRuneInString` from the
end for a negative index or bound). A longer one indexed past its first 4
characters gets a `lamStrIndex`: its ASCII run, its character count and the
byte offset of every 4th character after the run (`uint32`), built in one
pass and cached in 16 slots (`atomic.Pointer`, keyed by the string's data
pointer and length; an entry keeps its string alive, so the pair identifies
the string), so a scanner loop over a long string stays linear and an index
inside the ASCII run costs a cache lookup. `lamStrLen` uses a cached index
when there is one and otherwise counts (`utf8.RuneCountInString` past the
ASCII run) without building one; `len(s) == 0` (and `!= 0`, `> 0`, `<= 0`)
stays Go's `len(s)`, and `len(bytes(s))` is Go's `len([]byte(s))`, which Go
computes without a copy. A stepped slice works on the bytes of an ASCII
string and on `[]rune(s)` otherwise. An index out of range panics with
`lamStrIndexError`, a `runtime.Error` (`index out of range [i] with length
n`, character positions), so `lamExc` raises it as `IndexError` at the Lam
line like Go's own index faults. Loops (`for c in s`, `enumerate(s)`),
`reversed(s)` and comprehensions range over the runes; `enumerate(s)` counts
the positions while ranging over the string (`__lamCharPosN`, no `[]rune`
copy). `lamstrings` counts
characters (with `lamStrLen`) in `length`, the positions of `index` /
`lastIndex` and the padding widths.

#### Loop-invariant `str` views

A `for` / `while` loop reading a `str` local or parameter as `s[i]`,
`s[a:b]`, `s[a:]` or `len(s)` that the loop never rebinds (no assignment,
loop target, `go!` block or nested function with `nonlocal s` touching it;
a module variable never qualifies) computes a view of the string once,
before the loop: its leading ASCII run, its character count and, for a long
string, the marks of its cached `lamStrIndex` (`lamStrViewOf` returns a
copy of the index; a string of up to 64 bytes is counted, without marks).
The reads inside the loop take it along:

```go
__lamStrV1 := lamStrViewOf(src)
_ = __lamStrV1
for pos < lamStrLenV(&__lamStrV1) {
	c = lamStrAtV(src, pos, &__lamStrV1)
	...
}
```

`lamStrAtV` / `lamStrLenV` / `lamStrSliceV` (given the view's `.head`
too, which keeps it within Go's inlining budget) / `lamStrFromV` are
inlined:
inside the ASCII run an index or a slice is a byte slice and the length a
field; past it they read the marks (no cache lookup), and fall back to
`lamStrAt` / `lamStrSlice` / `lamStrFrom` for a short non-ASCII string and
for a fault, so results and `IndexError`s are the same. A nested loop
uses the outermost loop's view. Reads in a lambda, a nested function or
class, or a `defer` inside the loop keep the plain helpers (they may run
once `s` has been rebound), and so do f-string slots.
`compiler/tests/unit/test_str_runtime.lam` checks every helper against Go's own
character walk (ASCII, mixed, invalid UTF-8, short and indexed strings,
every index and bound, concurrently).

### Native JSON lowering

A `json` annotation triggers the compiler-managed `lamjson` support module and
lowers to `LamJSON`, a wrapper around canonical Go JSON values
(`map[string]interface{}`, `[]interface{}`, primitives, or nil). Contextual
literal lowering emits string-keyed maps and interface slices, then
`lamJSONLiteral(...)` validates and normalizes the members of the new object
or array in place (it was just built and is referenced nowhere else); a
nested literal is a `lamJSONLiteral` of its own, so no level is copied. The
builtin `json(value)` and other non-literal values go through
`lamJSONMust(...)`, which converts Lam collections (a copy) and shares json
values (a `LamJSON`, also one returned by `__json__`): their tree is already
normalized. A Lam `__json__()` method lowers to the
stable internal Go protocol `LamJSON() LamJSON`; custom classes require the
explicit `json(instance)` conversion.

```lam
payload: json = {"user": {"name": "Ada"}, "scores": [8, 13]}
name: str = payload.user.name
payload["active"] = true
```

Conceptually lowers to:

```go
var payload LamJSON = lamJSONLiteral(map[string]interface{}{"user": lamJSONLiteral(map[string]interface{}{...}), ...})
var name string = lamJSONRaw(lamJSONGet(lamJSONGet(payload, "user"), "name")).(string)
lamJSONSet(payload, "active", lamJSONMust(true))
```

`LamJSON` implements `json.Marshaler`, `json.Unmarshaler`, `fmt.Stringer`,
`driver.Valuer`, and `sql.Scanner`. This lets `encoding/json`, HTTP responses,
Redis helpers, and JSON/JSONB database parameters consume the same native value
without exposing ordinary dictionaries. `Json.toDict` / `toList` deliberately
unwrap it when collection algorithms are desired. Its encoder
(`lamJSONMarshal` / `lamJSONMarshalString`, also behind `MarshalJSON`,
`String` and `Json.encode`) writes the `encoding/json` bytes for the shapes a
json tree and Lam collections have into a pooled buffer, and hands any other
value (and anything it cannot write the same way) to `encoding/json`, so bytes
and errors never differ.

## Variable declarations

```lam
x: int = 10
name: str = "Alice"
items: list[int] = [1, 2, 3]
```

→

```go
var x int = 10
var name string = "Alice"
var items []int = []int{1, 2, 3}
```

Without a type annotation the compiler falls back to `:=` inference.
Re-assignment (`x = 5`) always emits a plain `=`. The semantic checker hands
the type it inferred for a first plain assignment to the transpiler (the
`_lam_inferred_type` attribute on the `assign` node): a concrete type is
recorded for the name (so `for ch in s`, `r.unwrap() > 1` and method
dispatch see it) and, when the value's own Go shape differs, the
declaration is lowered like `name: T = value` (`var name T = ...`). Types
mentioning `any`, unknown names or type parameters keep plain `:=`; values
holding un-awaited async handles stay untyped (their element type is the
handle, `chan func() T`).

### Discard target (`_`)

`_` is the Go blank identifier — it's already declared by the
runtime, so the transpiler never decorates it with `:=`. The
assignment-target visitor (`_visit_assign` in
`compiler/transpiler_part6.lam`) detects a single bare `_` LHS
and emits `_ = expr` instead of the usual `:= / =` choice:

```lam fragment
_ = side_effect()
```

→

```go
_ = side_effect()
```

This keeps "call for side effects" idiomatic without needing a
dummy variable, and avoids the `no new variables on left side of :=`
build error that would otherwise fire.

## Constants (`const`)

```lam
const PI: float = 3.14
const COUNT = 10        # type inferred from the literal

func main() {
    const greeting = "hello"
}
```

→

```go
var PI float64 = 3.14
var COUNT int = 10

func main() {
    var greeting string = "hello"
}
```

The transpiler emits a Go `var`, not a Go `const` — Go's `const`
requires a compile-time evaluable RHS, while Lam allows any
expression. Immutability is enforced earlier, by the semantic checker
(see `compiler/semantic*.lam`): every scope tracks a `const_names` set
and any later `assign_stmt`, `augassign`, `annassign`, or
`const_stmt` targeting one of those names is rejected with
`cannot reassign constant `…`` or `redeclaration of constant `…``.
The protection is on the *binding*, not the value: `arr[0] = 1` and
`obj.field = 2` are still allowed when `arr` and `obj` are const.

## Function types

```lam fragment
op: func(int, int) -> int = add
ops: list[func(int, int) -> int] = [add, mul]
cb: func()                = noop
```

→

```go
var op func(int, int) int = Add
var ops []func(int, int) int = []func(int, int) int{Add, Mul}
var cb func() = Noop
```

A lambda lowered where a `func(...)` Go type is expected (`_typed_value_to_go`:
arguments, annotated targets, returns, `func`-typed fields, `foreach`) takes
that type's parameters and result (`_split_go_func_type`); a `func(...)` with
no result emits a void Go closure whose expression body is a statement
(`func(n int) { fmt.Println(n) }`). Without a context, a lambda whose body
is a call producing no value (`print`, a user function without a return
type) is void too, and a lambda with all parameters typed has the Go type
`func(P...) R` (its `-> R` annotation or the inferred body type).

A call to a function value held by a local or parameter
(`_func_value_call_args`) lowers an inline list / dict / set literal or
comprehension argument with the matching parameter type of the value's
`func(...)` Go type: `size(["a"])` with `size: func(list[str]) -> int` emits
`size([]string{"a"})`. A function value read from a collection element
(`fns[0]("a", [Item(1)])` with `fns: list[func(str, list[Item]) -> int]`)
and one a call returned (`maker()(x)`) shape their arguments the same way.

The grammar rule is `type_func: "func" "(" [type_func_params] ")" ["->" type_expr]`,
so the parameter list is wrapped in its own AST node and the return is
optional. `_type_expr_to_go` walks the children explicitly, mapping
each parameter type and joining them as `func(P1, P2, ...) R` (or
`func(P1, P2, ...)` when the return is absent). Function types may
appear anywhere a regular type does — parameters, return clauses,
variable annotations, generics, container element types.

`int(x)` / `float(x)` / `bool(x)` lower by the static type of `x`
(`_conversion_to_go` in `compiler/transpiler_part4.lam`): numerics use Go
conversions (`bool(n)` → `n != 0`); `bool` → an inline `1`/`0` function; `str`
→ an inline `strconv.Atoi` / `ParseFloat` / `ParseBool` call that panics with
`ParseError: cannot parse ...` (no stdlib import is forced); `json` →
`lamJSONToInt` / `lamJSONToFloat` / `lamJSONToBool` from `lamjson`; a class
defining `__int__` / `__float__` / `__bool__` → that method; a declared `any` →
an inline type switch accepting every integer kind (`int`) / floating kind
(`float`) / `bool`, panicking with `TypeError: int(...) expects an integer, got
<type>` otherwise.

`Result[T]` is a compile-time payload annotation rather than a runtime Go
generic. The stdlib class still has two `any` fields (`value`, `error`), so
`Result.Ok(v)` and `Result.Err(e)` lower to ordinary static-method calls and
store payloads as `interface{}`. The compiler carries `T` through local,
imported, overloaded, and propagated calls for Lam-side member/type checks;
contextual lowering inserts a Go assertion when an annotated assignment,
return, call argument, or collection element needs one, including values read
through `unwrap()` or `unwrapOr(...)`. Inline `unwrap()` / `unwrapOr(...)` on
a receiver whose payload is statically known — a local or parameter annotated
`Result[T]` (tracked in `_var_result_payloads`), or a call whose declared
payload is in `_result_payload_go_types` (per overload variant), or a call of
a function value whose declared Lam type returns `Result[T]`
(`_func_value_lam_type`: a function-typed local or parameter, a field, also of
an imported class, a collection element or a returned function) — lowers to
`x.Unwrap().(T)` (`?` and the `Result[T]` items of a returned list alike); as a bare statement the assertion is omitted. With a target
of `Result[T]`, `Result.Ok(<collection literal | comprehension | ternary>)`
lowers its argument through `_typed_value_to_go` with `T`, so the stored value
has the concrete Go type later assertions expect; an int argument for a
`float` payload is stored as `float64(x)` and a subclass instance for a
base-class payload as its upcast (`NewCircle()._lamUp_Shape()`)
(`_result_ok_payload_conversion`). The payload assertions themselves
(`_result_payload_assert_go`) accept an `int` for `float64` and, for a class
with subclasses, any descendant through its `_lamUp_<Base>()` view, and, for
a `[]T` / `map[string]T` payload, a `[]interface{}` / `map[string]interface{}`
converted element by element (each element through the same assertion), so a
`Result` built outside a typed context unwraps too. The assertions are
idempotent, so a value already converted (`lamAs[int](r.Unwrap(), "an
int")` from the call, then an `int` declaration) is not boxed and converted
again. A lambda's `-> Result[T]`
annotation is its return key like a function's, so its `Result.Ok(...)`
argument is typed by `T`. Direct `.value`, `.error`,
and `unwrap()` / `unwrapOr(...)` on payload-unknown or `any` results retain
the dynamic fallback:

```lam
from lamerrors import Result

err: Result = Result.Err({"code": 400})
raw: any = err.error
```

## Control flow

### `if` / `elif` / `else`

```lam fragment
if x > 0 {
    print("pos")
} elif x == 0 {
    print("zero")
} else {
    print("neg")
}
```

→

```go
if x > 0 {
    fmt.Println("pos")
} else if x == 0 {
    fmt.Println("zero")
} else {
    fmt.Println("neg")
}
```

When a local is assigned on every continuing branch, Lam treats it as
available after the control-flow join. Go does not leak block-local
declarations, so the emitter hoists one typed `var` before an `if` or exhaustive
unguarded-wildcard `match` and lowers branch writes to assignments. Branches
that return or raise do not participate in the join.

### isinstance narrowing

Where `isinstance(x, T)` holds (see `docs/SYNTAX.md` → "isinstance" →
"Narrowing"), the region starts by binding a *shadow* of the local in its
own Go block scope, so the outer variable keeps its Go type and the region
is lowered with `x` typed as `T` (`compiler/transpiler_part9.lam`; the
analysis of where a test holds, `compiler/narrowing.lam`, is shared with the
semantic checker so both narrow the same names):

```lam fragment
func side(s: Shape) -> int {
    if not isinstance(s, Square) {
        return 0
    }
    return s.side
}

if isinstance(x, Square) {
    print(x.side, x.area())
}
```

→

```go
func Side(s *Shape) int {
	if !(func() bool { _, ok := s._lamDyn().(interface{ _lamIs_Square() *Square }); return ok }()) {
		return 0
	}
	{
		s, _ := func(v interface{}) (*Square, bool) { if t, ok := v.(interface{ _lamIs_Square() *Square }); ok { return t._lamIs_Square(), true }; return nil, false }(s._lamDyn())
		_ = s
		return s.Side
	}
}

if func() bool { _, ok := x._lamDyn().(interface{ _lamIs_Square() *Square }); return ok }() {
	x, _ := func(v interface{}) (*Square, bool) { ... }(x._lamDyn())
	_ = x
	fmt.Println(x.Side, x._lamVirt_Area())
}
```

| Narrowing | Shadow |
|---|---|
| hierarchy class to a subclass (also from `any` / an interface) | the `*T` view of the most-derived object (`_lamDyn()` / `_lamIs_T()`), so virtual calls keep reaching the overrides |
| `any` / interface to a class outside any hierarchy | `x, _ := interface{}(x).(*T)` |
| to an interface | `x, _ := interface{}(x).(I)` |
| `any` to `int` / `float` / `str` / `bool` | `x, _ := interface{}(x).(int)` (`float64`, `string`, `bool`) |
| `json` to a scalar | `x, _ := lamJSONRaw(x).(int)` |
| `any` to `list` / `dict` | a `[]interface{}` / `map[string]interface{}` view (the value itself when it already has that Go type, else a reflection copy) |
| a class / interface `x != None` (and the guard side of `x == None`) | nothing: `x` is marked non-`None` over the region (`_nonnil_names`), its members skip `lamNN` |

- `if` / `elif` / `else` branches and `while` bodies bind the shadow at the
  top of their Go block; the statements after an early-exit guard are
  wrapped in `{ ... }` holding it.
- The right operand of `and` / `or`, the branches of a ternary and a
  comprehension result bind it inside a closure:
  `cond && func() bool { x, _ := ...; _ = x; return x.Side > 2 }()`,
  `func() int { if cond { x, _ := ...; return x.Side }; return 0 }()`. An
  operand using `?` is not narrowed: its propagation is a statement of the
  enclosing function, emitted before the condition.
- Because the shadow is a separate Go variable, a local assigned in the
  region is never narrowed there (the assignment would only reach the
  shadow), nor is a global, a field, or a name a `go!` block reads.

### `for` / `while`

`for x in iterable` becomes `for _, x := range iterable` for slices/channels
and `for x := range iterable` for dict/set-shaped maps, so a single loop
target receives keys. Use `for k, v in mapping` when both map keys and values
are needed.
`for i, x in enumerate(xs)` becomes `for i, x := range xs`; with a start
(`enumerate(xs, 1)`, `start=k`) the Go index is `i__lamRaw` and the loop
binds `i := i__lamRaw + 1` (a non-constant start is evaluated once into
`__lamEnumStartN` before the loop).
`for i in range(n)` becomes `for i := 0; i < n; i += 1`.
`while cond` becomes `for cond`.
Both loop kinds support an `else` suite, which is emitted using a small
per-loop boolean guard (`_lamLoopBreakN := false`, set by `break` in that
loop's own body and tested after it), so nested and sequential loop-`else`
statements keep independent flags. A statically non-empty literal or integer `range` can promote
body assignments to the continuing outer flow when the loop contains no
`break`/`continue`; the emitter hoists matching typed storage. Empty, unknown,
or early-exit loops keep conservative assignment state.

### `try` / `catch`

`try`/`catch`/`finally` blocks compile to a Go closure with `defer
recover()` (the keyword is `catch`, not `except`):

```lam fragment
try {
    do_thing()
} catch ValueError as e {
    print(e)
} finally {
    cleanup()
}
```

→

```go
func() {
    defer func() {
        if r := recover(); r != nil {
            e := fmt.Sprintf("%v", r)
            _ = e
            fmt.Println(e)
        }
        cleanup()
    }()
    do_thing()
}()
```

Because the body runs inside that closure, a `return X` in the `try` body
or in a handler stores `X` in the enclosing function's named result
`retval` (functions, methods, static methods — generic or not — nested
functions and block lambdas whose body
contains a `try` anywhere — also inside a loop, a branch or a `match` case
— get `(retval T)`, and a closure ends with a bare `return`), sets
`__lamShouldReturn` and leaves the closure; `if __lamShouldReturn { return }`
after it leaves the function. Inside a `do { }` body the value goes to the
`do` block's return slot instead and the check becomes
`if __lamShouldReturn { return nil }` (leaving the `do` closure, after which
the function returns the recorded value). A multi-value result gets one
named result per value (`(retval0 int, retval1 string)`, assigned with
`retval0, retval1 = n, "ok"`).

A catch-less `try { } finally { }` lowers the same way (the IIFE without the
recover `defer`), so `finally` runs when the statement ends, not when the
function returns. The `finally` `defer` is emitted with the same
`return` handling as the body (`_emit_finally_defer`). When the block holds
a `return` / `?` / loop jump of its own, the defer starts with
`__lamFinExcN := recover()` and ends with `if __lamFinExcN != nil {
panic(__lamFinExcN) }`: leaving the block early skips the re-raise, which
cancels the exception (Python semantics). A loop jump there also clears
`__lamShouldReturn` (it discards a pending `return`), and a `return`
overwrites the named result. A `try` inside the block saves
`__lamShouldReturn` (`__lamFinRetN`) and restores it at the end, since that
`try` resets the shared flag.

A `try` with both `else` and `finally` nests a second IIFE for the body and
its recover dispatch inside the one holding the `finally` defer; between
them `if __lamShouldReturn || __lamJumpN != 0 { return }` skips `else`, and
`else` runs in the outer IIFE (`if !__lamCaughtN { ... }`, a per-statement
flag the recover sets), so it runs before `finally` and its exceptions
escape the statement's clauses. Without `finally`, `else` follows the IIFE.

`break` / `continue` inside one of these closures (the try body, a catch
clause, `finally`, or a `do` body) whose loop encloses the closure use a
per-statement flag `__lamJumpN := 0`, declared before the closure only when
the statement holds such a jump (`_own_loop_jumps` skips nested loops,
functions and lambdas): the jump sets it (`1` break, `2` continue) and
leaves the closure (`return`, or `return nil` from a `do` body), and
`if __lamJumpN == 1 { break }` / `if __lamJumpN == 2 { continue }` after the
closure perform it (through the next enclosing closure's flag when the
statement is itself nested in one; a loop-`else` flag is set as for a plain
`break`). Every loop body and every callable boundary resets the context
(`_loop_jump`), so a jump in an inner loop stays a plain Go `break`.

`raise` and `throw` (its alias) both become `panic(...)`; Python
exception types (`ValueError`, `TypeError`, …) are formatted as
`fmt.Sprintf("Name: %v", arg)`. The two keywords share a single
`raise_stmt` AST node, so downstream passes don't distinguish them.

A clause naming a user class (`catch AppError as e`) tests the most-derived
object behind the recovered value (`_lamIs_AppError()`, see "Virtual dispatch
and subtyping"), so it also catches subclasses declared in other modules and
base-typed values that hold one; the binding is typed as the class
(`e, _ := ...` of type `*AppError`, the subclass's `AppError` view), so
`e.message` and `e.code()` (dispatching to overrides) work directly. A
catch-all binding (`catch e`) stays the raw `interface{}` value.

### `?` (Result propagation)

The postfix `?` operator desugars to a temp + early-return inside the
enclosing function. Each `?` allocates a fresh `__qN` from the
transpiler-global counter:

```lam fragment
from lamerrors import Result

func double(s: str) -> Result {
    n: int = parseInt(s)?
    return Result.Ok(n * 2)
}
```

→

```go
func Double(s string) *Result {
    __q1 := ParseInt(s)
    if !__q1.Ok() { return __q1 }
    var n int = __q1.Value.(int)
    return Result_Ok(n * 2)
}
```

The `.Value.(T)` cast asserts the callee's payload type whenever it is known
(`Result[int]` gives `.Value.(int)`), whatever the surrounding context: the
`?` value is an operand there, so `return Result.Ok(parse(s)? * 2)` emits
`Result_Ok(__q1.Value.(int) * 2)` although `Result.Ok(...)` expects an
`interface{}`, and `x: float = parse(s)? * 2` emits
`float64(__q1.Value.(int) * 2)`. The payload type is also the `?`
expression's type hint, so operators
around it widen ints next to floats, concatenate strings and type list
comprehensions. Only an unknown or `any` payload (an untyped `-> Result`, a
`Result[any]`) takes the target Go type of the immediate typed context: typed
assignments, returns, call arguments, and collection elements all route
through `_typed_value_to_go`, which publishes the expected type for the
`propagate` branch in `_expr_to_go`. In `any` contexts, such as `return
Result.Ok(parseInt(s)?)` with an untyped `parseInt`, the immediate argument
type wins over the enclosing `-> Result` return type and the substitution
stays plain `__qN.Value`.

A signature-level payload marker such as `Result[int]` lowers to the same
`*Result` shown above. The marker improves Lam-side inference but is erased
because the runtime `Result.Value` and `Result.Error` fields remain
`interface{}`. At most one payload marker is accepted. For an unannotated
assignment, the compiler carries the payload through local/imported function
and static-method metadata, emits the matching assertion (for example
`__q1.Value.(*Document)`), and records the concrete receiver for later member
and default-argument dispatch. Public payload-class metadata is harvested from
the resolved module without creating a user-scope binding, so callers import
only the function they use. Overloads may declare different payloads
(`parse(text: str) -> Result[str]` next to `parse(doc: json) -> Result[json]`),
so payload metadata is recorded per overload variant and the `?` site resolves
the variant from the argument types exactly like call dispatch does; an
overloaded call whose variant cannot be resolved keeps the plain
`__qN.Value` instead of asserting another variant's type. This metadata is part of the versioned library
cache so warm builds behave like cold builds. Before emission, the semantic
pass also rejects known non-`Result` operands, while unknown/`any` operands
retain the dynamic fallback. The same expression model validates propagated,
ternary, comprehension, operator/generic, and instance-method return values.
Known non-void function/static/inferred-instance calls used as bare statements
produce Lam warnings; dropped `Result`/`Option` calls use handle-or-discard
wording instead of surfacing as generated-Go noise.

Multiple `?` in one statement just allocate consecutive temps
(`__q2`, `__q3`, …); the prelude lines are emitted in source order so
each guard runs before later operands evaluate.

The cast published by the statement applies to its own `?` value only: it
stops at a member access, call, index, collection or comparison around the
`?` (`a: str = (m.make()?).key` asserts the `Result`'s payload class, then
reads `.Key`). The lexer reads `f()?.y` as the token `?.` (`getattr_safe`);
before each statement is checked, `compiler/safe_nav.lam` rewrites a
`getattr_safe` whose receiver is a `Result` (the semantic checker's type)
into `getattr(propagate(receiver), y)`, receivers first, and the checker
reports any other `?.` (safe navigation was removed in 4.12); the
transpiler, which only sees checked code, rewrites every `?.` that way, so chains
`load()?.next()?.next()?` work link by link. F-string slots are lowered
from the trees the semantic checker parsed, rewrote and typed for that
f-string (`NodeAnnotations.fstringSlotTrees` of the f-string token), so a
slot gets the same types as the same expression outside an f-string
(`f"{pair()[1].size}"` asserts the tuple element) and one slot text reading
other variables elsewhere keeps its own types; a slot the checker recorded
no tree for is parsed when the f-string is lowered and gets the same `?.`
rewrite on a copy of the slot tree (`f"{word()?.toUpper()}"`), and so does an expression-bodied lambda's body
when the lambda is lowered (block bodies are statements). The receiver of
`f()?.m()` is lowered once (`_reuse_lowering`): the method call reuses the
`__qN.Value` the receiver produced instead of evaluating `f()` and its
guard a second time.

A lambda is its own return target: `?` in its body returns the `*Result`
from the lambda when it returns `*Result` (`-> Result[T]`) and panics
otherwise, whatever the enclosing function or `do` block returns
(`_q_propagate_ok` is set from the lambda's own result type). The guard of
a `?` in an expression body is emitted inside the lambda, which then gets a
block body:

```go
var r *Result = Apply(func() *Result {
    __q1 := Fails()
    if !__q1.Ok() { return __q1 }
    return Result_Ok(__q1.Value.(int) + 1)
})
```

A comprehension whose element or filter holds a `?` keeps the `?` inside
its loop: the closure returns `([]T, *Result)`, each `?` guard returns
`nil, __qN`, and the statement prelude binds the value and propagates the
error with the same guard as a plain `?`:

```go
__lamComp2, __lamCompErr2 := func() ([]int, *Result) {
    _result := []int{}
    for _, n := range xs {
        __q1 := Half(n)
        if !__q1.Ok() { return nil, __q1 }
        _result = append(_result, __q1.Value.(int))
    }
    return _result, Result_Ok(nil)
}()
if !__lamCompErr2.Ok() { return __lamCompErr2 }
```

### `do { } catch err { }`

A `do`/`catch` block lowers to a Go IIFE with return type `*Result`,
followed by a check on the IIFE's `.Error` field:

```lam fragment
from lamerrors import Result

do {
    n: int = parseInt(s)?
    print(n)
} catch err {
    print(f"failed: {err}")
}
```

→

```go
__rdo1 := func() *Result {
    __q1 := ParseInt(s)
    if !__q1.Ok() { return __q1 }
    var n int = __q1.Value.(int)
    fmt.Println(n)
    return Result_Ok(nil)            // implicit success-tail
}()
if __rdo1.Error != nil {
    err := func(v interface{}) *Error {
        if e, ok := v.(*Error); ok { return e }
        if e, ok := v.(interface{ _lamIs_Error() *Error }); ok { return e._lamIs_Error() }
        return NewError("", fmt.Sprint(v), v)
    }(__rdo1.Error)
    fmt.Println(fmt.Sprintf("failed: %v", err))
}
```

The handler's `err` is typed `*Error`: an `Error` (or the `Error` view of a
subclass instance) is used as is, any other propagated value is wrapped with
an empty kind (`Error.__str__` prints just the message then, so the output is
unchanged). A module declaring its own `Error` class keeps the raw value.
A member of `Error` read on a `Result`'s `error` field (`r.error.kind`) goes
through the same view (with `nil` kept for a success result):
`func(v interface{}) *Error { if v == nil { return nil }; ... }(r.Error).Kind`.

Inside the IIFE, the same `?` lowering applies — but the `return __qN`
exits the closure, not the surrounding function, so the error pops
out as the IIFE's value. A Lam `return` inside the body still leaves the
enclosing function: it stores the value in `__lamDoRetVN`, sets the flag
`__lamDoRetN` and returns `nil` from the closure; right after the closure
`if __lamDoRetN { return __lamDoRetVN }` performs the real return (routed
through the enclosing `try` or async lowering when there is one). A
`try`-with-`catch` inside the body is its own IIFE: after it,
`if __lamShouldReturn { return nil }` leaves the `do` closure, and a `?`
inside that `try` (body or catch) stores its error in the closure's named
result (`func() (__lamDoErrN *Result)`), sets `__lamShouldReturn` and
leaves the try IIFE, so the closure returns the error. The same `?` in a
`try` of a `-> Result` function stores it in `retval`. `_visit_do_stmt` pushes a fresh
`declared_vars` scope around both the body and the handler so locals
don't leak between consecutive `do` blocks. `catch _` binds nothing (no
`_ := __rdoN.Error`, which Go rejects as `no new variables`); a
`try`'s `catch _` / `catch E as _` likewise skip the `r` binding. The source must directly
`from lamerrors import Result` for the emitted `*Result` /
`Result_Ok` references to resolve; scoped imports are accepted, while a
transitive import is deliberately insufficient.

### `match`

A match of literal / value / or-patterns over a scalar subject (`int`,
`float`, `str`, `bool`) without guards, bindings or a `break` in a case
body compiles to a Go `switch` with each case body inlined
(`case 1 | 2` → `case 1, 2:`, `case _` → `default:`).

Every other match lowers to an if/else chain over the subject, evaluated
once into `__lamMatchN`:

```go
{
	__lamMatch1 := subject
	if <case 1 condition> {
		<case 1 bindings>
		<case 1 body>
	} else if <case 2 condition> {
		...
	} else {            // `case _` / an unguarded capture
		...
	}
}
```

An if/else chain ending in `else` is a Go terminating statement when every
branch returns (a function may end with such a match), and a `break` /
`continue` inside a case body targets the enclosing loop — inside a Go
`switch`, `break` would only leave the switch.

Each pattern is compiled twice from the same description: as the
condition (plain checks become an `&&` chain; anything that binds names
or needs intermediate values becomes `func() bool { ...; return guard }()`,
returning `false` at the first failed check, with the names bound so the
guard can read them) and as the binding prologue of the case body (the
same extraction without the checks). A `?` in the guard keeps its
`__qN := ...` prologue inside that condition closure, so it runs only when
the case is tried; an error is stored in a per-case `__lamGuardQN_M`
variable and makes the condition true, and the case body starts with
`if __lamGuardQN_M != nil { return __lamGuardQN_M }`. Patterns are typed by
the subject:

- typed lists index the slice (`len(s) == 2`, `s[0]`); `*rest` copies
  `s[i:len(s)-k]` into a new slice of the same element type; tuples assert
  each element to its declared type;
- typed dicts look keys up with `v, ok := m[k]`; `**rest` copies the
  remaining entries into a map of the same type;
- class patterns on a class-typed subject read the (promoted) fields; a
  subclass pattern on a base-typed subject, and any class pattern on an
  `any` / interface subject, tests the most-derived object
  (`_lamIs_<C>()`, see "Virtual dispatch and subtyping") and binds the
  narrowed view, for subclasses declared in any module; classes outside any
  hierarchy use a direct type assertion;
- `any` subjects use small helper closures declared at the top of the
  match block, only when needed: `__lamMatchEq` (numeric-aware equality),
  `__lamMatchSeq` / `__lamMatchMap` (a `[]interface{}` / `map[string]interface{}`
  view, through `reflect` for typed slices and string-keyed maps),
  `__lamMatchInt` / `__lamMatchFloat` (builtin type patterns) and
  `__lamMatchRaw` (sees through a `json` value stored in `any`);
- `json` subjects match on `lamJSONRaw(value)` and re-wrap bound
  sub-values with `lamJSONWrapRaw` so they stay `json`.

### Top-level statements

Top-level declarations stay Go package-level declarations. The module's
top-level statements are emitted, in file order, into one function per
module, and a single `func init()` in the main file calls those functions
in dependency order (a depth-first walk of the import graph from the main
file, imports in source order, each module once, the main file last):

```go
var items []int = []int{}   // declared before the first statement
var total int               // declared after one: zero value here

func lamModuleInit_main() {
	items = append(items, 3)
	total = len(items)      // assigned in file order
}

// Top-level statements of every module, in import order.
func init() {
	lamModuleInit_registry_1a2b3c4d()
	lamModuleInit_main()
}
```

Library modules name their function `lamModuleInit_<module>_<hash>`; a
module without top-level statements emits none and gets no call. Names
first assigned inside top-level blocks are declared as package-level
`var`s before the init function assigns them.

## Functions

```lam
func add(a: int, b: int = 2) -> int {
    return a + b
}
```

→

```go
func Add(a int, b int) int {
    return a + b
}
```

- Default arguments are not part of the Go signature. The compiler records
  the defaults in `_func_defaults` and injects them at every **call site**
  that omits the trailing arguments.
- Variadics (`func f(xs: ...int)`) become Go variadics (`xs ...int`). The
  compiler remembers variadic functions in `_variadic_functions`.
- `private func` or a leading underscore produces an unexported name.
- Overloads dispatch on **arity, parameter type, and contextual return type**.
  The transpiler walks the per-name `_overload_variants` list after the pre-scan
  and assigns each variant a stable Go-name suffix: `Name_<argcount>` when
  arities differ, `Name_<argcount>_<sigSuffix>` when parameter signatures differ,
  and `Name_<argcount>_<sigSuffix>_ret_<returnSuffix>` when only return types
  differ. Call sites infer parameter signatures through `_infer_call_arg_sig`
  (an argument that is a call of a function or static method contributes its
  declared result type, `_declared_call_result_go_type`); keyword arguments
  are also returned by name (`CallArgSig.keywords`) and matched to each
  variant's parameter names (`_overload_variants_by_keywords`) when the
  source-order signature matches no variant. Annotated assignments, enclosing returns, and typed receiving parameters
  publish `_expected_expr_go_type`, which selects a matching return variant.
  `Result[T]` still lowers to runtime `*Result`, but `_overload_return_key`
  retains the payload as a compiler-only key such as `*Result[int]`; identical
  parameter lists can therefore dispatch to distinct Result payload variants.
  Unresolved ambiguity selects the first matching source-order candidate.
  Instance, static, inherited, interface, defaulted, and imported-library
  overloads share the same metadata and dispatch path; interface signatures and
  overload sets are serialized with imported module metadata. Variadic functions (`*args`) still can't
  be overloaded.

Bare references to user functions (e.g. passing `handler` as a value)
resolve to the Go public name so they can be used as first-class values.

### Unused-local silencer

Go treats unused locals as a hard build error
(`declared and not used`). Lam aims for warn-don't-error semantics
on advisory diagnostics, so the transpiler defuses the conflict by
emitting defensive `_ = name` lines in function and block scopes for
locals that were declared but never referenced. Take this Lam:

```lam
func compute() {
    x = 42
    y = 99
    print(y)
}
```

The transpiler emits:

```go
func Compute() {
    x := 42
    y := 99
    fmt.Println(y)
    _ = x
}
```

The implementation lives in `_emit_unused_local_silencers`
(`compiler/transpiler_part8.lam`) and the block-scope wrappers in
`compiler/transpiler_part6.lam` and `transpiler_part7.lam`. Each scope snapshots
`declared_vars`, lets its suite walk run, then diffs the post-walk set
against the snapshot to find scope-local declarations. Each remaining
name is searched for word-boundary references in the slice of
`output_lines` emitted during that scope (with `//line` directives
stripped and Go string, rune and comment text masked, so source paths or a
`"err: ..."` message can't false-positive); names that appear
exactly once — i.e. only in their own declaration line — get a trailing
`_ = name` before the scope closes.

Limitations:

- **Compiler-internal names** (anything starting with `_` or
  `__`) are excluded from the diff so we don't churn output for
  things the user can't see (`__qN` from `?` propagation,
  `__lamPanicked` etc.).

Pair this with the **semantic checker's unused warnings**
(unused imports, unused parameters, unused locals — see
[`SYNTAX.md`](#/docs/syntax?h=compiler-diagnostics)) to get the full
warn-don't-error stack: Lam tells the user, the transpiler keeps
Go happy, the build proceeds.

## Classes

```lam
class Point {
    static originCalls: int = 0

    func init(self, x: int, y: int) {
        self.x = x
        self.y = y
    }

    func distance(self, other: Point) -> float {
        dx: int = self.x - other.x
        dy: int = self.y - other.y
        return float((dx * dx) + (dy * dy))
    }

    static func origin() -> Point {
        Point.originCalls += 1
        return Point(0, 0)
    }
}
```

→

```go
type Point struct {
    X int
    Y int
}

var Point_originCalls int = 0

func NewPoint(x int, y int) *Point {
    return &Point{X: x, Y: y}
}

func (s *Point) Distance(other *Point) float64 {
    var dx int = s.X - other.X
    var dy int = s.Y - other.Y
    return float64((dx * dx) + (dy * dy))
}

func Point_origin() *Point {
    Point_originCalls += 1
    return NewPoint(0, 0)
}
```

- Fields are inferred from the constructor body (`self.foo = ...`) and
  from top-level annotations inside the class. A class-body initializer
  (`count: int = 0`) becomes an assignment `s.Count = 0` in every
  constructor (including the generated no-`init` one), emitted after the
  embedded parents are allocated and before the `init` body; inherited
  defaults are assigned through the parent path (`s.Base.Count = 0`). A
  subclassed class with defaults also gets `func (s *Base)
  _lamFieldDefaults()` (its own defaults only), which a subclass declared
  in another module calls on the parent path (`s.Base._lamFieldDefaults()`)
  so the initializers are lowered in the defining module's namespace.
- `self` in method bodies is rewritten to `s`.
- Static methods are emitted as plain functions named
  `<Class>_<method>`. Callers who write `Class.method(...)` or
  `Class.method()` via the transpiler are mapped onto that. A `private
  static func` is the unexported `<class>_<method>` (first character
  lowercased); `Class.method` used as a value (`Hooks.run(Hooks.double)`,
  a `func`-typed local, list element or field) names the same Go function
  its calls use, so a private one is `hooks_double`.
- Static variables are emitted as package-level `var` declarations named
  `<Class>_<field>`. `private static` variables lower to an unexported
  package variable by lowercasing the first character of that generated
  name. Reads, assignments, and augmented assignments written as
  `Class.field` are mapped onto the package variable.
- Dunder operator methods are rewritten per `DUNDER_OPS` (`__add__` →
  `Add`, `__eq__` → `Eq`, etc.).

### Inheritance

`class Child(Parent)` compiles to Go struct embedding: `Child` gets an
anonymous `*Parent` field, so Go field and method promotion makes parent
members reachable from child values. Lam code calls inherited methods normally,
for example `self.greet()` inside a child method or `dog.greet()` at a call
site.

Inside a child with exactly one unnamed parent, `base` is a compile-time alias
for the embedded parent field. A parent initializer call:

```lam fragment
class Child(Parent) {
    func init(self, name: str) {
        base.init(name, "internal")
    }
}
```

lowers to assigning the embedded parent pointer from the parent constructor:

```go
s.Parent = NewParent(name, "internal")
```

`base.__init__(...)` lowers the same way as `base.init(...)`.

There is no special `super()` support today. `super` is treated like an ordinary
name and is reported as undefined unless user code defines it. To call the
parent implementation explicitly, use the parent alias, such as
`base.method(...)` or a named alias; those calls are always static.

#### Virtual dispatch and subtyping

Methods are virtual, like Python and Java, and a subclass instance is usable
wherever its base class is expected. Go embedding alone gives neither: the
receiver of an inherited method is the embedded `*Parent` (so `self.area()`
inside it runs the parent's own method), and a `*Square` is not a `*Shape`.
The compiler knows the whole program's class hierarchy (the driver collects
every module's classes, so a library knows which of its classes the program
subclasses) and adds a little machinery to the classes that need it:

```lam fragment
class Shape {
    func area(self) -> int { return 0 }
    func describe(self) -> str { return f"area {self.area()}" }
}

class Square(Shape) {
    func area(self) -> int { return 9 }
}

func total(shapes: list[Shape]) -> int { ... s.area() ... }

s: Shape = Square()
```

→

```go
type Shape struct {
    _lamSelf lamVirtualShape // most-derived object; nil for a plain Shape
}

type lamVirtualShape interface {
    Area() int
}

func (s *Shape) _lamBindSelf(v interface{}) {
    if iv, ok := v.(lamVirtualShape); ok { s._lamSelf = iv }
}

func (_lamRecv *Shape) _lamVirt_Area() int {
    if _lamRecv._lamSelf != nil { return _lamRecv._lamSelf.Area() }
    return _lamRecv.Area()
}

func (s *Shape) _lamDyn() interface{} {   // the most-derived object
    if s == nil { return nil }
    if s._lamSelf != nil { return s._lamSelf }
    return s
}
func (s *Shape) _lamIs_Shape() *Shape { return s }
func (s *Shape) Format(f fmt.State, verb rune) { ... }  // see below

func (s *Shape) Describe() string {
    return "area " + strconv.Itoa(s._lamVirt_Area())
}

func (s *Square) _lamUp_Shape() *Shape { if s == nil { return nil }; return s.Shape }

func NewSquare() *Square {
    s := &Square{}
    s.Shape = &Shape{}
    s.Shape._lamBindSelf(s)
    return s
}

var s *Shape = NewSquare()._lamUp_Shape()
... n += s._lamVirt_Area() ...
```

- **Representation.** A base-typed value stays a plain `*Shape`: field access
  is a direct (promoted) field read and needs no accessor. Where a `Square`
  flows into a `Shape` (argument, assignment, re-assignment, return, field,
  list/dict literal element, `append` / `insert` /
  `extend([...])`, `d[k] = v`, `??`, ternary, `==` with a base-typed value)
  it is converted to its embedded parent with the nil-safe, inlinable
  `_lamUp_Shape()` (one method per ancestor; grandparents included). Lists
  stay invariant: an existing `list[Square]` is not a `list[Shape]` (the
  semantic checker reports it), only element-wise uses convert.
- **Dynamic dispatch.** Every class that has a subclass anywhere in the
  program gets `_lamSelf` (bound by each subclass constructor in every
  embedded ancestor, after the parents are allocated and again after an
  explicit `base.init(...)` / alias `init` call or an inherited
  constructor, which replace the parent pointer), `_lamBindSelf` and an
  interface listing the methods it defines that a descendant overrides
  (for a generic class `lamVirtualRegistry[T]`; an override counts when its
  signature is the parent's with the type parameters bound consistently,
  `(T)string` overridden by `(*User)string` in `class Users(Registry[User])`).
  Each such method gets a wrapper `_lamVirt_<M>` that Go inlines. A call
  `x.m(...)` — `self.m()` inside the class or any receiver from outside —
  lowers to `x._lamVirt_M(...)` only when a strict descendant of the static
  class of `x` overrides `m`; every other call (classes never subclassed,
  methods nobody overrides, a subclass receiver whose own method is final)
  is a direct Go call exactly as before, so hot loops over plain classes
  are unaffected. A plain `Shape` pays one nil check per virtual call, a
  subclass instance an interface call.
- **Covariant returns.** Go has no covariant methods: `func (s *AppProblem)
  WithError(...) *AppProblem` does not implement an interface method
  returning `*Problem`. A method some descendant overrides with a subclass
  return type is listed in the interface as an adapter,
  `_lamOv_Problem_WithError(...) *Problem`, that the defining class
  implements by calling its own method and every overriding class by
  calling its override and upcasting the result
  (`s.WithError(...)._lamUp_Problem()`); classes that do not override
  inherit their parent's adapter by promotion. The override itself keeps
  its Go name and its own return type, so calls through an `*AppProblem`
  are direct and typed, and `_lamVirt_WithError` forwards to the adapter.
  Static methods are package-level functions named after their class
  (`AppProblem_validation`), so a subclass static of a base static's name
  is another function.
- **Dynamic class.** `_lamDyn()` returns the most-derived object and
  `_lamIs_C()` (defined on every class in a hierarchy and promoted to all
  its descendants) recovers its `*C` view, so `isinstance(x, Square)` on a
  `Shape` is `_, ok := x._lamDyn().(interface{ _lamIs_Square() *Square })`,
  a class pattern `case Square(side=n) as sq` on a `Shape` subject binds
  the narrowed `*Square`, and the same test powers class patterns on `any`
  / interface subjects and typed `catch` clauses, for subclasses declared in
  any module. `isinstance(x, Shape)` with `x` statically a `Shape` or a
  subclass is `x != nil`. A base-typed value converted to an interface type
  or `any` is stored as its most-derived object (`x._lamDyn()`), so interface
  calls reach the overrides too.
- **Printing.** Classes in a hierarchy implement `fmt.Formatter`: the
  object prints as `&{...}` with its own fields, the parent part as a
  nested `{...}` (`&{{sq} 3}` for a `Square` with `side = 3` whose `Shape`
  part has `name = "sq"`), the internal `_lamSelf` never shows, a base-typed
  value prints its most-derived object, and `__str__` (own or inherited)
  still wins. Classes outside any hierarchy keep Go's default formatting,
  except a class with a parameterless method lowering to Go `Error()`,
  `String()` or `GoString()` (`func error(self) -> str`): it gets the same
  `Format` method, so that method does not make `print`, f-strings or the
  message of a thrown object use it (only `__str__` / `__repr__` do).
  The unexported field is also skipped by `encoding/json`.
- `self.m()` called from inside a parent's *constructor* while that parent is
  being built by `base.init(...)` still runs the parent's own method: the
  binding happens when the parent constructor returns.
- Dispatch stays static for dunder methods (printing dispatches through
  `Format`) except the conversions `__json__` / `__html__` / `__xml__` /
  `__str__` / `__repr__`: an explicit call (`p.__json__()`) goes through
  `_lamVirt_<M>` like other methods, and the runtime of `json(p)`,
  `html(p)`, `xml(p)` and markup slots converts the most-derived object
  (`lamDynamicValue`, the value's `_lamDyn()`), so a base-typed value runs
  the subclass's override. Dispatch also stays static for generator methods,
  methods with their own type parameters,
  overloaded method names, method values (`self.m` without a call) and
  overrides whose signature spells a generic base's type parameter
  differently (`get(self) -> int` overriding `Box[T].get(self) -> T`).
- Downcasts are explicit: `sq: Square = shape` is a compile error; narrow
  with a class pattern (`match shape { case Square() as sq { ... } }`) or
  test with `isinstance`, which binds the downcast view where the test
  holds (see "isinstance narrowing").
- In a diamond (`D(B, C)` with `B(A)` and `C(A)`) each path embeds its own
  `A`; the upcast to `A` uses the first base's path.

#### Constructors

A class without its own `init` inherits the constructor of its nearest
ancestor that has one (bases searched depth-first, left to right, like
Python's MRO for non-diamond hierarchies): same parameters, defaults and
named arguments, with generic base type arguments substituted
(`class IntBox(Box[int])` gets `NewIntBox(value int)`). The constructor
allocates the parents, applies the class-body field defaults, builds the
parent the `init` comes from with its constructor and binds the object into
it:

```go
func NewDog(name string, age int) *Dog {
    s := &Dog{}
    s.Animal = &Animal{}
    s.Animal._lamBindSelf(s)
    s.Animal = NewAnimal(name, age)
    s.Animal._lamBindSelf(s)
    return s
}
```

A class that declares `init` is checked against its own `init` only; the
child constructor signature does not need to match the parent signature, and
parent parameters do not need defaults merely because the child constructor
has different parameters. A class with no `init` anywhere in its ancestry gets
a no-argument constructor.

When a child constructor is emitted, the compiler first allocates zero-value
embedded parent structs, for example `s.Parent = &Parent{}` (grandparents and
imported parents included), before running the child constructor body.
Explicit parent initializer calls replace that zero-value parent with the
result of `NewParent(...)`; the child's class-body defaults for fields the
parent declares (`sides: int = 4` in `Square` over `Shape`'s `sides: int = 0`)
are applied again afterwards unless the parent's `init` assigns the field
itself.

Multiple inheritance embeds each parent pointer:

```lam fragment
class ServiceAccount(account: Account, flags: Flags) {
    func init(self, owner: str) {
        account.init(owner, "service")
        flags.init(true)
    }
}
```

The aliases are compile-time names for those embedded parent fields, so
`account.label()` lowers to `s.Account.Label()`. If multiple parents provide
the same inherited member, unqualified access through `self.member` or
`obj.member` is rejected as ambiguous unless the child overrides that member.
Using `base` in a multiple-parent class is also rejected; name the parent
aliases instead.

### Interfaces

```lam
interface Greeter {
    func greet(self) -> str
}
```

→

```go
type Greeter interface {
    Greet() string
}
```

Interfaces are never wrapped in pointers.

Interface methods register their parameter names and declared defaults under
`Interface.method` (like class methods), and that metadata crosses module
boundaries. A call whose receiver is typed by the interface (a parameter, an
annotated local, a field, a loop / comprehension variable or a lambda
parameter, recognised by its Go type) lowers its arguments with it: omitted
trailing arguments get the interface's defaults and keyword arguments are
reordered, so `n.name()` with `func name(suffix: str = "") -> str` emits
`n.Name("")`.

## Expressions

| Lam                                | Go                                                                        |
|------------------------------------|---------------------------------------------------------------------------|
| `a + b`                            | `a + b`                                                                   |
| `a / b`                            | `float64(a) / b` (operands converted) for a non-zero constant `b`, else a closure raising `ZeroDivisionError` on a zero divisor (see "Python division") |
| `a // b`, `a % b` (ints)           | a closure typed by the operands flooring the quotient / giving the remainder the divisor's sign; Go's `a / b` / `a % b` when `a` is provably non-negative and `b` provably positive; `a >> k` / `a & (2^k - 1)` for a power-of-two constant `b`; integer constants fold |
| `a // b`, `a % b` (a float operand) | a closure over `math.Mod` / `math.Floor` (CPython's algorithm)            |
| `xs + ys` (lists)                  | `append(append([]T{}, xs...), ys...)`: a fresh slice (operands untouched), list literals typed `[]T`; mixed element types build a `[]interface{}` (other slices converted element by element) |
| `xs += ys` (list)                  | `xs = append(xs, ys...)`                                                  |
| `a ** b`                           | two ints: `lamIPow(a, b)` (exact, wrapping; a negative exponent panics with `ValueError`), two literals fold to a constant, a literal exponent 1 to 4 is the product itself (`(x * x)`, `func(b int) int { return b * b }(f())` for an operand that is not a name: the same wrapping result); otherwise `math.Pow(float64(a), float64(b))` (a `float64` operand: `a + b ** c` converts `a`) |
| `a in xs`, `a not in xs`           | Container-aware membership test for strings, lists, dicts, and sets          |
| `expr as T`                        | The conversion of an annotated assignment to `T` (`_typed_value_to_go`), or a checked `_lamIs_<C>` downcast; see [Inline casts](#inline-casts-expr-as-t) |
| `xs == ys`, `d == {...}` (lists, dicts, sets) | `slices.Equal` / `maps.Equal` for comparable element types (a literal side typed by the other side), `slices.EqualFunc` through an element class's `__eq__`, `reflect.DeepEqual` otherwise (nested collections, `any` elements, different element types); `!=` negates |
| `not x`                            | `!x`                                                                      |
| `x and y`, `x or y`                | `x && y`, `x \|\| y`                                                      |
| `a if c else b`                    | Go ternary via IIFE typed by its branches (`func() string { ... }()`); joined with `+` to a `str`, it is a `string` closure even when one branch's type is not tracked |
| `name := expr`                     | IIFE binding `name` locally and returning it (binding does *not* escape)  |
| f-strings `f"x={x}"`               | `fmt.Sprintf("x=%v", x)` with method-call translation; when every slot is a `str`, `int`, `bool`, `html`, `xml` or `json` without a format spec, a string concatenation (see [F-string concatenation](#f-string-concatenation)): `f"{entry}_{size}.avif"` with declared `str` slots → `entry + "_" + size + ".avif"`, an `int` of a declared type → `strconv.Itoa(n)`, a slot hinted `str` without a declared type → `lamSlotText(x)`, html / xml / json → `lamValueText(page)`; an f-string without slots is a Go string literal |
| `s[i]` / `s[a:b]` / `len(s)` on a `str` | by character: `lamStrAt` / `lamStrSlice` / `lamStrLen` (see [`str` by character](#str-by-character)) |
| `xs[a:b]`, `xs[a:]`, `xs[:b]` (list, no step, no negative literal bound) | `xs[a:b]` through a closure clamping the bounds like Python: a view sharing the list's storage (Go semantics) |
| `xs[:]` (list)                     | `append(make([]T, 0, len(xs)), xs...)`: an independent copy, as in Python |
| `xs[a:b:k]`, `xs[-k:]` (list)       | a closure resolving negative bounds and the step into a new slice of the same type |
| `xs[-1]` (constant negative index) | `xs[len(xs)-1]` (an IIFE for a non-trivial receiver); still an `IndexError` when out of range |
| `xs[i]` on a list / tuple, `i` not provably non-negative | `xs[i+len(xs)&(i>>63)]` (see "Runtime negative indexes") |
| `xs[a:b:c]` with negative / stepped bounds | typed IIFE keeping the receiver's Go type (`[]T`), reflection only for unknown receivers (a string there is sliced by `lamStrStep`) |
| `d[k] ?? fallback` on a map        | comma-ok lookup: the fallback for a missing key                            |
| `ref ?? fallback` on a class reference / interface value | `func() T { if __lamL := ref; __lamL != nil { return __lamL }; return fallback }()` typed as the reference; `load()? ?? d` tests the raw payload (see "`None` at run time"); `a ?? b ?? c` nests as `a ?? (b ?? c)` |
| a `list[T]` / `dict[K, T]` where `list[any]` / `dict[K, any]` (or `list[float]` for ints) is expected | `_container_widening_go`: an IIFE copying the elements into a new `[]interface{}` / `map[K]interface{}` (element-wise for nested lists, `float64(e)` for ints; `nil` stays `nil`) |
| `1.5 * n` with `n: int`            | `1.5 * float64(n)` (int operands of a mixed int/float expression)          |
| an `int` where a `float` is expected | `float64(n)`: `_typed_value_to_go` widens an int-typed value for a `float` target (arguments, returns, collection elements, declarations, fields, `+=` / `-=` / `*=`), and calls of `func(float)` values convert their int arguments |
| `[expr for x in xs if c]`          | IIFE building a `[]T` slice: `T` from the typed context, else from `expr` with the loop variables typed by their iterables (lists, strings, dicts, `range`, `enumerate`), else `interface{}`; one unfiltered `for` over a list or dict held in a name pre-sizes it (`make([]T, 0, len(xs))`), over `range(a, b)` by its count capped at 65536 (a hint: a huge range left by an exception at its first item allocates nothing more) |
| `{k: v for x in xs}`               | IIFE building a `map[K]V` (pre-sized like a list comprehension: `make(map[K]V, len(xs))`) |
| `{expr for x in xs}`               | IIFE building a `map[K]bool` in a typed set context, otherwise `map[interface{}]bool` |
| `(expr for x in xs)`               | Same eager slice lowering as the list comprehension form                   |
| `[expr for a, b in pairs]`         | IIFE loop with typed positional unpacking; map targets lower directly to `for a, b := range` |
| `{a, b, c}` (set literal)          | IIFE that inserts each element into a `map[K]bool` in typed contexts (deduplicates) |
| `len(x)`                           | `len(x)`                                                                  |
| `str(x)` / `repr(x)`               | `fmt.Sprintf("%v", x)` / `fmt.Sprintf("%#v", x)`; `str(x)` of an `html`, `xml` or `json` value is `lamValueText(x)` (lamjson: the value's own `String()`, rendered or encoded once, not copied again by fmt; a string as is, any other value through fmt, so a value the compiler typed wrongly still formats as before); of a declared `str` the value itself, of a declared `int` / `bool` `strconv.Itoa(x)` / `strconv.FormatBool(x)`, of a value hinted `str` without a declared type `lamSlotText(x)` |
| `x in xs` on a list of strings, numbers or booleans | an IIFE comparing the elements with `==` (no `reflect.DeepEqual` boxing), the item its argument (evaluated once, before the list); on a literal list of `str` or `int` constants a `switch` on the distinct constants (`func(_v string) bool { switch _v { case "r", "w": return true }; return false }(mode)`), which Go compiles to a search |
| `int(x)` / `float(x)`              | `int(x)` / `float64(x)`                                                   |
| `print(...)`                       | `fmt.Println(...)`                                                        |
| `input(prompt)`                    | `bufio.NewScanner(os.Stdin)` one-liner                                    |
| `File.open(path, "w")`             | `File_open(path, "w")`, returning `*Result` with `File` payload metadata   |
| `xs.length()`                      | `len(xs)`                                                                  |
| `xs.append(v)`                     | `xs = append(xs, v)`                                                      |
| `xs.pop()` / `xs.pop(i)`           | IIFE that returns the removed (last / `i`-th) element and shrinks `xs`    |
| `xs.map(fn)`                       | IIFE that builds a typed result slice from callback/context information   |
| `xs.filter(fn)`                    | IIFE that keeps elements where `fn(_v)` is true                           |
| `xs.reduce(fn[, init])`            | IIFE that accumulates (in `init`'s type when given, else the element's)   |
| `xs.any(fn)` / `xs.all(fn)`        | IIFE with early return                                                    |
| `xs.foreach(fn)`                   | IIFE with no result                                                       |
| `xs.sort([compare][, inplace])`    | `sort.SliceStable` copy by default; when `inplace=true`, sorts and returns `xs` |
| `xs.sort(key=f)` / `xs.sort(f)` with a one-parameter `f` | `sort.SliceStable` comparing `f(x)` (ordered keys natively, `any` / `json` / type-parameter keys by kind, others by `%v`) |
| `sorted(xs, key=f, reverse=b)`     | `sort.SliceStable` copy preserving the receiver/context element type; `key` compares `f(x)` |
| `sorted` / `xs.sort()` / `min(xs)` / `max(xs)` of `list[any]`, `list[json]`, `list[T]` | an inline `func(a, b interface{}) int` comparing by kind (`reflect`): numbers numerically, strings by bytes, `false < true`, `None` < bool < number < str < other (by `%v`); `min` / `max` loop over the list (`slices.Min` needs `cmp.Ordered`) |
| `min(a, b)` / `max(a, b, c)` | Go's builtin `min` / `max`: as is for same-typed ints, strings and operands of one type parameter (`T: ordered`), with `float64(...)` conversions when a float is mixed in |
| `min(xs, key=fn)` / `max(a, b, key=fn)` | an inline `func(xs []T) T` keeping the first value with the smallest / largest `key(v)` (keys compared like `sorted`'s; an empty list panics with `ValueError`) |
| `reversed(xs)` / `reversed(s)`     | `func(src []T) []T` filling a new slice back to front (same slice type); for a `str`, `[]rune(src)` read back to front into a `[]string` |
| `enumerate(xs)`                    | IIFE materializing index/value pairs as `[]interface{}` tuples            |
| `isinstance(x, T)`                 | Type-specific runtime check: assertion, nil test, or `reflect.Kind` (`lamJSONRaw(x)` first on `json`; `isinstance(x, None)` is `false` for a value type) |

**Grouping.** The parser drops parentheses (`(b + c)` is just the
`arith_expr` node), and Go's precedence differs from Python's (`<<`, `>>`
and `&` bind like `*` in Go but looser than `+` in Python), so every
emitter joining operands with an operator (`go_operand` in
`compiler/transpiler_state.lam`) measures the loosest operator at the top
level of each emitted operand and parenthesizes it when Go would group it
differently: a lower precedence, or an equal one on the right of a
non-associative operator (`a - (b + c)`, `a * (b << c)`, `-(b + c)`).
`tests/tests/test_operator_precedence.py` compares thousands of generated
groupings of every operator pair (ints, floats, strings, bools, unary
operators, ternaries, comparisons) with Python's own evaluation. A
comparison of an `int` and a `float` (`n < x / 2`, `c < a ** b`) converts
the `int` operand, and `2 << n` with a constant left operand is an `int`
(`int(2) << n`) so it also builds in a `float` context.

For class operands, arithmetic/unary/comparison expressions dispatch through
the corresponding dunder method. Before emission, semantic analysis validates
operator-method arity, required boolean comparison returns, right-operand
compatibility, and the declared result type; unknown/`any` operands remain
dynamic. Generic call signatures use the same recursive unifier when type
arguments are omitted, including nested containers, imported functions/classes,
and return-type specialization.

The `xs.map`, `xs.filter`, `xs.any`, `xs.all` lowerings detect whether the
argument refers to a user function (in any of its renamed forms: raw,
`_go_public_name`, `_go_private_name`) and skip unnecessary interface
assertions when the callback already has a concrete return type. For lambdas,
an explicit `lambda (...) -> T` return annotation or an enclosing assignment
such as `names: list[str] = nums.map(...)` shapes the emitted result slice;
otherwise the body's type does (`words.map(lambda w: len(w))` is a `[]int`),
and the expression type of a `map` / `filter` / `sort` / `reduce` call feeds
the next link of a chain. A builtin passed by name (`words.map(len)`) is
wrapped in a function literal.

Membership lowering follows the container shape: strings use
`strings.Contains`, maps and sets emit a key-presence lookup, literal lists of
`str` / `int` constants a `switch`, lists of comparable elements a loop with
`==`, and other lists a small loop using `reflect.DeepEqual` so nested
collection elements can be tested without triggering Go's
non-comparable-slice errors. Chained comparisons
such as `1 < x < 10` are lowered pairwise with `&&`.

### Python division

`/`, `//` and `%` follow Python: `/` is always a float division, `//`
floors toward negative infinity and `%` takes the sign of the divisor, for
ints and floats, and every zero divisor raises `ZeroDivisionError` (a
string panic `"ZeroDivisionError: <message>"`, so `catch ZeroDivisionError`
/ `ArithmeticError` match it). Go's `/` and `%` truncate toward zero and a
float division by zero is an infinity, so the transpiler emits a small
closure called in place (Go inlines it), typed by the operands' Go types,
and uses Go's operator only where it already agrees:

| Lam | Go |
|---|---|
| `n / 2` (`n: int`) | `float64(n) / 2` |
| `x / 2.5` (`x: float`) | `x / 2.5` |
| `n / d` | `func(a, b float64) float64 { if b == 0 { panic("ZeroDivisionError: division by zero") }; return a / b }(float64(n), float64(d))` |
| `n // d` | `func(a, b int) int { if b == 0 { panic(...) }; q := a / b; if a%b != 0 && (a < 0) != (b < 0) { q-- }; return q }(n, d)` |
| `n % d` | `func(a, b int) int { if b == 0 { panic(...) }; r := a % b; if r != 0 && (r < 0) != (b < 0) { r += b }; return r }(n, d)` |
| `len(xs) // 2`, `i % 2` (`i` from `range(n)`) | `len(xs) / 2`, `i % 2` |
| `-7 // 2`, `-7 % 2` | `(-4)`, `1` (folded) |
| `n // 4`, `n % 8` | `n >> 2`, `n & 7` (a power-of-two constant: two's complement floors) |
| `x // y`, `x % y` (a float operand) | a closure over `math.Mod` / `math.Floor` (CPython's `_float_div_mod`) |
| `k //= d`, `g /= n` | `k = <closure>(k, d)`, `g = <closure>(g, float64(n))`; `g /= 2` stays |

Go's operator is used for `//` and `%` when the dividend is provably
non-negative (the `compiler/index_bounds.lam` analysis below) and the
divisor provably positive (a positive constant, or a local the same
analysis bounds at 1 or more, such as `n: int = 1000`). A chain such as
`a * b // c % d` is folded left to right, each step typed by the previous
one. Operands of a
type parameter keep Go's operator for `//` and `%` (the constraint
decides); `/` converts them with `float64(...)`. The semantic checker
types `int / int` as `float`, so assigning it where an `int` is expected
is reported with a hint to use `//`.

### Runtime negative indexes

`xs[i]` on a list or tuple counts from the end when `i < 0` (Python
semantics; a `str` index is `lamStrAt`, see [`str` by
character](#str-by-character)). Unless the index is provably non-negative, the index
gets a branch-free adjustment: `i>>63` is `-1` (all bits set) for a
negative `int` and `0` otherwise, so `i + len(xs)&(i>>63)` adds the length
only to a negative index. It stays inlined, costs no branch misprediction
on mixed signs, and an index still out of range panics with Go's runtime
index error, which `catch IndexError` (and `LookupError`) recognises.

| Lam | Go |
|---|---|
| `xs[i]`, `xs[i] = v`, `xs[i] += v` | `xs[i+len(xs)&(i>>63)]` |
| `xs[f(k)]` (index evaluated once) | `xs[func(i, n int) int { return i + n&(i>>63) }(f(k), len(xs))]` |
| `make()[i]` (receiver evaluated once) | `func(s []int, i int) int { return s[i+len(s)&(i>>63)] }(Make(), i)` |
| `rows(k)[i] = v` (target with such a receiver) | `(*func(s []int, i int) *int { return &s[i+len(s)&(i>>63)] }(Rows(k), i)) = v` |
| `xs[k]` with `for k in range(len(xs))` | `xs[k]` |

A receiver is reused as written when evaluating it twice has no effect
(names, fields, `grid[r]` with a name or constant index); an index of
another integer type is converted with `int(...)`. Maps (`d[k]`), `json`
values and classes with `__getitem__` are unaffected.

`compiler/index_bounds.lam` decides which indexes skip the adjustment: per
top-level function or method it computes a lower bound for each local
whose every assignment is bounded (the greatest fixpoint of
`bound(x) = min(bounds of the values assigned to x)` over `x = e`,
`x += e`, `x -= <constant>`, `x++`, `for x in range(...)`,
`for x, _ in enumerate(...)`, widened to unknown when a bound keeps
decreasing; parameters, destructuring and other bindings are unknown;
module globals are never trusted), stores them on the `funcdef`, and the
getitem lowering asks whether the index expression has a non-negative
lower bound given them (constants, `len(...)`, `abs`, `min` / `max`,
`a + b`, `a - <constant>`, `*` and `//` of non-negative values, `a % b`
with a non-negative `b`, ternaries; `/` is a float, never an index),
including in f-string slots. `xs[len(xs) - 1]` on a side-effect-free
receiver is also left as is: its index is `-1` only for an empty `xs`,
out of range either way.

### Destructuring assignments

New tuple targets use `:=`; fully existing targets use `=`. Literal tuple/list
right sides are emitted as individual Go values. Function calls retain Go
multi-return form, while semantic analysis chooses the matching overload and
uses its linked return annotation for arity/element checks. The same metadata
survives imported-library cache entries and covers Go-backed wrappers declared
with `-> (T, U)`.

A `tuple[...]` value is a `[]interface{}`: unpacking one stores it in a
temporary and asserts each position to the element type the checker
recorded on the target (`__lamTup1 := Lists()` then
`xs, ys := __lamTup1[0].([]int), __lamTup1[1].([]string)`), so the locals
are typed Go variables; `for k, v in rows()` asserts the positions of each
element the same way, and `t[1]` of any tuple-typed expression (a call, a
loop variable, `rows[0]`, a negative index, also in an f-string slot) is
asserted to its element type.
Literal right sides convert each value to its target's type
(`a, b = t[1], t[0]`).

## Modules and imports

```lam
from lammath import Math
from lamos import Os
```

- Every imported module is transpiled to its own Go source file alongside
  the user program. Dotted modules map to nested Lam paths, so
  `from lamwebp.io.files import readWebp` resolves
  `lamwebp/io/files.lam` or `lamwebp/io/files/__init__.lam`. Only that
  module and its transitive imports are bundled; sibling package files do
  not become implicit dependencies. When an import cycle leads back to the
  entry file (`lamc pkg/scope.lam` with `pkg/conn.lam` importing `.scope`),
  the entry is not bundled again (it is `main.go`); its declarations are
  harvested like a library's, from a copy of its tree, so the modules
  importing it back lower its classes, statics and signatures.
- Classes, static methods, and top-level defaults are exposed under
  `<ModuleName>_symbol` names. For the common case
  (`from mod import Class`), the transpiler rewrites `Class.method(...)`
  to the flat `Class_method(...)` function.
- Bundled Lam libraries are written with a neutral `_lam.go` suffix, for
  example `test` becomes `lib_test_lam.go` and `lamwebp.codec` becomes
  `lib_lamwebp__codec_lam.go`. This avoids Go's special `*_test.go`
  convention, where files are excluded from normal `go build`. A user
  module named `test` or `foo_test` therefore still links into the binary.
  Module casing is preserved (`PascalCaseLib` becomes
  `lib_PascalCaseLib_lam.go`) rather than normalized during emission.
- A module may opt into a Go import by writing `go! { import "pkg" }`.
  Imports from go blocks are consolidated into a single Go import group.
  The standard-library packages the lowerings ask for are kept only when
  the emitted code references them (`reflect.`): an expression lowered
  twice (a list-method lambda, first untyped, then with its element type)
  would otherwise leave `"reflect" imported and not used`.
- An imported module's `func main()` is not emitted (`_omit_main`): the
  program's entry point is the compiled file's. Its body's imports go with
  it: `print` there asks for no `"fmt"`, and a `go! { import "os" }`
  package only `go!` blocks inside that `main` spell is left out of the
  import group (a package the code never names, such as a `_` import, is
  kept). A module without any `main` is a library module like any other.
- Defaults, arities, parameter names, Go parameter types, variadic markers and
  static-method metadata from library modules are merged into the main
  transpiler before it walks the main file, so call sites in the user's program
  can fill in library defaults and contextually lower anonymous collection
  arguments exactly like their in-file counterparts. A `go!` implementation
  body does not hide its surrounding Lam signature: stdlib/package constructors,
  static methods, and inferred instance methods receive the same Lam-side call
  diagnostics as ordinary methods. Raw Go values and dynamic `any` receivers
  intentionally keep the conservative fallback.
- All modules of a program are emitted into **one Go package**
  (`package main`). Module namespacing (`compiler/namespacing.lam`) keeps
  same-name top-level definitions apart. When a name is defined by more than
  one linked module, every definition outside the main module (and outside the
  compiler-referenced classes `lamerrors.Result` / `Error` and
  `lamstrings.Strings`) is renamed:
  - functions, constants and module-level variables get a module-qualified Go
    name (`tag` in `alpha` → `Tag__alpha`, `Version` in `@acme/jwt.core` →
    `Version__acme_jwt_core`), applied to definitions, references and importers;
    imported-function metadata (signatures, defaults, overload variants, Result
    payloads) of a colliding name is taken from the defining module, so overload
    sets never merge;
  - classes and interfaces are renamed at the Lam level before any metadata is
    collected (`Config` in `one` → `Config__one`), so the Go type, the
    `NewConfig__one` constructor, static members (`Config__one_make`) and every
    compiler table follow.
- A class constructor `New<Class>` that is the Go name of another definition
  of the program (after the renames above), in the same module or another
  one — a class or interface `NewSite` next to `class Site`, a function
  `newSite()` — is renamed instead of the definition: `NewSite__ctor` (then
  `NewSite__ctor2`, ... while taken), recorded in every module's namespace
  plan (`constructor_go_names`, part of its cache key) so the declaration,
  every call, base-class construction in subclasses, the compiler's `Error`
  wrappers and `LAMMERGEIER.Site(...)` agree. A const or variable with that
  name gives way instead (module-qualified Go name). Raw `go!` code of a
  module that cannot see the other `NewSite` has `NewSite` rewritten to the
  new constructor (so the stdlib's `NewError(...)` keeps working next to a
  user `class NewError`). Classes of one module whose names differ only in
  the case of their first letter (`site`, `Site`) are the Go types `Site` and
  `Site__lam2` here too (`namespacing.type_go_names`), so only `NewSite` can
  clash.
- A static member `<GoClass>_<member>` (static method or field) that is the
  Go name of another definition of the program — a class `Site_make` next to
  `Site.make`, a function `site_list()`, a constructor, or another class's
  static (`A_b.c` next to `A.b_c`; the first in module path / class / member
  order keeps the name) — is renamed: `Site_make__static` (then
  `__static2`, ...), recorded in every module's namespace plan
  (`static_go_names`, part of its cache key) and used by the declaration,
  every call, method values and `LAMMERGEIER.Site.make()`
  (`_go_static_base`). A const or variable with that name gives way instead
  (module-qualified Go name). Raw `go!` code of a module that cannot see the
  other definition has `Site_make` rewritten to the renamed static.
- Imports are resolved before transpilation: `from m import x as y` and
  `import m as a` / `a.x` (including inside f-string placeholders) are
  rewritten in the AST to `x` (or its renamed form) when that name is free in
  the module; when it is taken (a local `x`, or another module's `x`) the alias
  keeps its own Lam name and maps to the right Go symbol.
- A local (variable, parameter, loop or comprehension variable) named like a
  function of the program is a plain Go local: its declaration uses its own
  name, and a function the module does not import has its metadata hidden in
  that module, so the declaration and every use (`one.start()`, `f(one)`,
  closures) agree; a local named like an imported function shadows it in its
  function, like Python.
- Raw `go!` code is rewritten for its own module's renamed definitions and for
  names imported without an alias (identifiers outside strings and comments;
  overload suffixes and `Class_static` prefixes included). Aliased imports and
  modules reached only indirectly are not followed: such raw code must use the
  generated Go name. Blocks and `go!(...)` expressions are rewritten the same
  way, and both also accept the Lam spelling of a call to such a function
  (`tag()` → `Tag()` / `Tag__alpha()`, see "`go!` escape hatches").
- What still has to be unique is reported before `go build` as a Lam
  diagnostic listing each module, its source location and a three-line
  snippet, instead of Go's `redeclared in this block` cascade: a clash between
  two definitions that cannot be renamed (the main module and a
  compiler-referenced class, or two of those) and raw `go!` declarations.

  ```text
  error: top-level symbol clash while linking main.lam
    Go `type Error` is declared by modules `main` and `lamerrors`
      - `main` at /app/main.lam:3
          >>>    3 | class Error {
      - `lamerrors` at <lamc>/lib/lamerrors.lam:24
          >>>   24 | class Error {
    help: rename one of the declarations. ...
  ```

  Methods, `func init()` and `_` never clash. Prefix raw `go!` helpers with a
  module-specific stem (`lamXml…`, `lamHttp…`).

## `go!` escape hatches

```lam
go! {
    import "hash/crc32"
}

func checksum(s: str) -> int {
    go! {
        return int(crc32.ChecksumIEEE([]byte(s)))
    }
}

inline: int = go!(42) # inside an expression
```

- **Top-level `go!`** blocks are emitted at file scope. `import` lines
  inside are merged with the compiler-generated imports so duplicates are
  not a problem. This is also where you declare **package-level Go
  variables** that need to be shared across handlers / lambdas / top-level
  functions (see below).
- **Inside a function body** a `go!` block is pasted verbatim where it
  appeared; the preceding and following Lam statements translate as
  normal.
- **Inline `go!(expr)`** substitutes the raw expression in place — useful
  for anonymous structs, type assertions, and other constructs the Lam
  grammar does not yet model directly.
- **Lam function names.** In both forms, a call written with the Lam
  spelling of a top-level function of the module (or of one imported without
  `as`) is lowered to its Go name: `go!(helper(options("a"), Origin))` emits
  `helper(Options("a"), Origin)`. The rewrite (`_resolve_raw_lam_function_names`
  in `compiler/transpiler_part8.lam`) only touches `name(` outside strings and
  comments and not after a `.`, skips Go predeclared names, overloaded
  functions and functions whose Go name is their Lam name (private
  functions), and leaves a name alone when a Lam local in scope, the raw Go
  of the same Lam function or a package-level `go!` block of the module
  declares it
  (`options := ...`, a parameter, `var`, `func`). Constants and module
  variables keep their Lam name in Go and need no rewrite.

### `self` / `s` rewrite — class methods only

Within a method body, inside a `go!` block, `self` is available as the
plain Go receiver `s` and `self.<Field>` is rewritten to `s.<TitleCased
Field>` (for example `s.Inner`, `s.Raw`). Apart from module renames,
`LAMMERGEIER.*` references and Lam-spelled function calls (above), this is
the **only** identifier-rewrite the transpiler performs inside `go!` blocks.

Outside class methods (top-level functions, plugin functions like
`func plugin(srv: Server)`, `lambda` handlers) **no `s` is bound** and
the literal text `s` resolves through normal Go lexical scoping. In
particular:

- A `srv: Server` parameter on a top-level function shows up as a Go
  function parameter and is reachable inside `go!` because Go scoping
  makes it so — the transpiler does *not* rewrite `srv`.
- For state that must outlive a single function call (counters,
  caches, mutexes), declare a package-level Go var inside a top-level
  `go!` block and reference it from handler-level `go!` blocks.

User-facing examples and a good/bad cheatsheet live in
[`SYNTAX.md`](#/docs/syntax) → "Scoping inside `go!` blocks" and
[`server_plugins.md`](#/docs/server_plugins) → "Identifier scoping inside
`go!`".

## Assertions, deletions, and other statement forms

| Lam                   | Go                                                                         |
|-----------------------|----------------------------------------------------------------------------|
| `assert cond, "msg"`  | `if !(cond) { panic("msg") }`                                              |
| `del x`               | `_ = x` (no-op; freed by GC)                                               |
| `del d[k]`            | `delete(d, k)`                                                             |
| `del xs[i]` (list)    | `xs = func(s []T, i int) []T { if i < 0 { i += len(s) }; _ = s[i]; return append(append(make([]T, 0, len(s)-1), s[:i]...), s[i+1:]...) }(xs, i)` (the bounds check raises `IndexError`; the kept items go to a new slice, so a view such as `ys = xs[1:]` is not shifted) |
| `del xs[a:b]` / `del xs[a:b:k]` | a closure clamping the bounds like Python and copying the kept items to a new slice (a step marks the removed positions) |
| `pass`                | emits nothing; the empty block is legal Go                                 |
| `with f as x: body`   | `try { body } finally { x.close() }`: an IIFE opening `x` then `defer x.Close()`, see [With](#with) |
| `yield expr`          | `__lamF.v = expr; __lamF.k = <continuation of the rest>; return lamGenYield`; generators compile to a state machine behind a generator handle, see [Generators](#generators) |

### With

`with a as x, b { body }` is lowered like `try { body } finally { ... }`
(`_emit_try`): the block runs in an IIFE that opens each resource in order,
each followed by the `defer` closing it, so the resources close when the
block ends — in reverse order, before the code after it, once per loop
iteration — and not when the enclosing function returns (Go's `defer`
scope, which a bare `{ x := a; defer x.Close() ... }` block had). `return`,
`break` / `continue` of an enclosing loop and `?` inside the block use the
try lowering's plumbing (`__lamShouldReturn`, the named `retval` results, a
`__lamJumpN` flag performed after the IIFE); an exception unwinds through
the defers. An item without `as` is bound to `__lamWithN`.

```go
// with Res(name) as r, Res("b") { return r.name }
__lamShouldReturn := false
func() {
    r := NewRes(name)
    defer r.Close()
    __lamWith1 := NewRes("b")
    defer __lamWith1.Close()
    retval = r.Name
    __lamShouldReturn = true
    return
}()
if __lamShouldReturn { return }
```

A user `defer` statement keeps Go's function scope.

### Generators

A generator function returns a generator handle, `*lamGenerator[T]`, on its
body compiled to a state machine (`compiler/transpiler_part10.lam`) in
continuation-passing style: the body is a continuation, a closure
`func(__lamF *lamGenFrame[T]) int`, and each `yield v` stores `v` and the
continuation running the rest of the body in the frame and returns:

```go
func Count(n int) *lamGenerator[int] {
	return lamNewStateGenerator[int](func(__lamF *lamGenFrame[int]) int {
		var i int = 0
		{
			var __lamGLoop1 func(__lamF *lamGenFrame[int]) int
			var __lamGResume2 func(__lamF *lamGenFrame[int]) int
			__lamGLoop1 = func(__lamF *lamGenFrame[int]) int {
				for {
					if !(i < n) { break }
					__lamF.v = i
					__lamF.k = __lamGResume2
					return lamGenYield
				}
				return lamGenDone
			}
			__lamGResume2 = func(__lamF *lamGenFrame[int]) int {
				i += 1
				return __lamGLoop1(__lamF)
			}
			return __lamGLoop1(__lamF)
		}
	})
}
```

The locals are ordinary Go locals captured by the continuations created
after them, so a suspended generator is data referenced by its handle (the
continuation in `__lamF.k`), not a goroutine stack: a handle dropped in a
cycle (`self.items = self.produce()`) is collected with the object. `Next`
runs continuations in a trampoline (`lamGenRun`): `lamGenJump` runs the
next `__lamF.k`, `lamGenYield` hands `__lamF.v` over, `lamGenDone` ends
the generator. Structured statements holding a `yield`:

- a statement list: the statements after a compound statement holding a
  `yield` become a named continuation (`__lamGK<n>`) created before it,
  which every path through the statement runs (`return __lamGK3(__lamF)`);
- `while` / `for`: the loop is a closure running a native Go `for` up to a
  `yield`; the continuation after the `yield` re-enters it. A `for` loop
  evaluates its iterable once into a snapshot indexed by a counter outside
  the closure (a slice, `lamGenMapKeys` of a dict, the runes of a string,
  the indices of `range`, `enumerate`), a generator handle (`Next`) or a
  channel, so the loop resumes at the next element. `break` runs the
  continuation after the loop, `continue` is Go's `continue` in the loop's
  `for` or re-enters the loop closure from a continuation. A continuation
  in a loop body that uses no local of the body is created once with the
  loop (`__lamGResume<n>`), not once per iteration (the locals it uses
  include the names in its f-string slots and in its `go!` blocks);
- `if` / `elif` / `else`, `match`: each branch (case body) ends with the
  statement's continuation;
- `try` / `catch` / `else` / `finally`: Go's `defer` / `recover` cannot
  span a suspension, so the frame holds the handler of the region running
  (`__lamF.h`), set when a region is entered (through the trampoline,
  which runs continuations of a region under a `recover`,
  `lamGenGuarded`). A `catch` handler (`__lamGHCatch<n>`) selects the
  continuation of the matching clause (the exception classified like
  `_emit_catch_dispatch`) or passes the exception on. A `finally` block is
  a continuation (`__lamGFin<n>`) ended by `lamGenResume`: code leaving the
  region records where it goes next in `__lamGPend<n>` (the code after the
  `try`, the close path of the enclosing region for `return`, a loop's
  continuation for `break` / `continue`, the `catch` handler of a `do`), an
  exception records itself in `__lamGExc<n>` and is re-raised there;
- `with a as x`: `x := a`, then a `finally` region running `x.Close()`;
- a loop over a generator call (`for v in inner()`, `yield from inner()`):
  the handle is owned (`inner().own()`) and the loop is a `finally` region
  stopping it;
- `do { } catch err { }`: a failing `?` in the body stores its `*Result`
  and runs the handler continuation (through the `finally` regions it
  leaves).

`return` in the body runs the close path of the innermost `finally` region
(`__lamGClose<n>`: its `finally` with `lamGenEnd` as what comes next, then
the enclosing regions'), else returns `lamGenDone`. In a body with such
regions each `yield` stores the close path of its state in `__lamF.c`; `Stop` (a loop over a generator call
left early, `Consume`'s deferred call) and `Close` (`g.close()`, the same
code) run it with `__lamF.closing` set — a `yield` reached meanwhile takes
the close path again (Python's `GeneratorExit`); an exception raised there
propagates to the caller, and the generator is ended either way
(`finish`, which also stops its cleanup). A `Close` finding the handle's
mutex taken (`TryLock`) — a step of `Next` running, whose body may itself be
calling it (typically a `finally` closing its object, which closes the
generator), another consumer, or the close path running — does not wait
(that would deadlock the body): it sets `closeReq`, and whoever holds the
mutex ends the generator when it releases it (`unlock`, once the step has
produced its value), or at once if it was released meanwhile; a `Next`
that was waiting for the mutex ends it before running a step. The hot path
of `Next` pays one plain atomic load for it. A generator value suspended in a region registers a
`runtime.AddCleanup` on its handle whose argument (`lamGenClose`) holds only
that close path, which runs on a fresh frame when the handle is collected
(`lamCloseCollectedGenerator`; an exception there is printed, `Exception
ignored in generator cleanup`). The close path captures what its `finally`
blocks use: if they use an object holding the generator, that object keeps
the cleanup's argument reachable and neither is collected — except for the
receiver of a method generator, below.

An instance-method generator whose close path may read `self`
(`close_path_reads_self`: a `finally` of a region holding a `yield` uses
it, or a `catch` / `do` around such a region or a `break` in its `finally`
can resume a body using it) is a `lamNewMethodGenerator[T, R](recv, "Class.method", k)`:
the receiver lives in the frame (`__lamF.r`) and every continuation using
it starts with `s, _ := __lamF.r.(*R)`, shadowing the method's receiver, so
no continuation captures it. The handle keeps it through the frame (the
body uses it strongly while the generator is iterated); the cleanup's
argument reaches it only through `lamGenRecv[R]` (`lamGenClose.self`),
which holds it strongly — or weakly (`weak.Pointer[R]`) while the generator
is stored in fields of the receiver's object. Every assignment of a
generator to a field of a class instance (`obj.f = v`, `self.f: generator[T] = v`)
is `lamGenStore(&obj.F, v, obj)`: it counts the store on `v` and the removal
on the generator it replaces, when `obj` is their receiver's object
(compared through `_lamDyn()`, so a generator of a base class method stored
in a subclass instance counts; a cheap pointer comparison otherwise, and
nothing for other generators). Dropping such an object then makes the
object and the handle unreachable together: the cleanup runs, finds the
weak receiver gone and prints `Exception ignored in generator
Class.method: its finally uses the object holding it, collected with it, so
it did not run; call close() before dropping the object` instead of
running the close path. Collected while the object is alive (the field
reassigned), the receiver resolves and the close path runs normally; once
no field of the object holds it any more, the generator holds its receiver
strongly again. Other values the close path uses that reference the object
(`o := self` before the `try`, a `with` resource holding `self`, a
generator of the object the body loops over) are still captured strongly.

- `for x in gen()` / `[f(x) for x in gen()]` (a generator call: the loop
  owns it) ranges over `gen().Consume`, which resumes the fresh handle
  without its mutex and stops it when the loop is left (`break`, `return`,
  `?`, an exception of the loop body: the generator's `finally` blocks run
  before the code after the loop); an exception of the body propagates to
  the loop.
- `for x in g` with `g` a generator value (variable, field, parameter)
  ranges over `g.Resume`: values come from `Next`, which holds the handle's
  mutex (concurrent consumers share the values) and leaves the generator
  suspended when the loop is left, so the next loop over `g` continues.

A body using `defer`, a `yield` as a value or a `?` inside a `try` /
`with` / `do` nested in a `do` holding a `yield` keeps the coroutine
lowering (`coroutine_construct`, with a compiler warning): a range-over-func
body `func(__lamYield func(T) bool)` whose `yield v` is
`if !__lamYield(v) { return }`, run in place by `Consume`
(`lamNewGenerator`; `lamNewIsolatedGenerator` when a `catch` or a `finally`
that returns or jumps sits around a `yield`, so it always runs apart) and
pulled from a coroutine (`iter.Pull`) by `Next` otherwise, stopped by a
cleanup when its handle is collected — unless the suspended goroutine
itself keeps the handle reachable. The runtime (`lamGenerator`,
`lamGenFrame`, `lamNewStateGenerator`, `lamNewGenerator`, ...; generic, in
`compiler/constants.lam`) is emitted once, in the main file, when a module
of the program uses a generator.

Top-level, instance, and static generator functions share this lowering.
Generic static generators preserve their type parameter and return a typed
handle:

```lammergeier
class Streams {
    static func values[T](items: list[T]) -> T {
        for item: T in items { yield item }
    }
}

for value in Streams.values([3, 1, 2]) { print(value) }
```

The generated signature is `func Streams_values[T any]([]T) *lamGenerator[T]`
(its body `return lamNewStateGenerator[T](func(__lamF *lamGenFrame[T]) int { ... })`),
and the loop becomes `for value := range Streams_values([]int{3, 1, 2}).Consume`.
The type `generator[T]` (and its other name `iterator[T]`) lowers to
`*lamGenerator[T]` (`-> generator[Circle]` returns a `*lamGenerator[*Circle]`,
a `g: generator[int]` parameter is a `*lamGenerator[int]`), and a generator
nested in a function is a closure returning its handle
(`inner := func() *lamGenerator[*Circle] { return lamNewStateGenerator[*Circle](func(__lamF *lamGenFrame[*Circle]) int { ... }) }`).
An instance-method generator is a method returning the handle, with the
body using the receiver as `self`. The loop variable takes the
generator's element type for the rest of the lowering: its Go type (a class
pointer keeps method calls typed) and, for `Result[T]`, the payload `T`, so
`batch.unwrap()` asserts `[][]string` for `Csv.batches`. Imported
generator metadata follows the module graph, so the same lowering applies when
`Streams` comes from an external library. Generic callable arguments also
contextually lower non-empty inline list literals to their concrete slice type
instead of leaking the callee's `T` into caller Go.

## Concurrency

- Every `async func` invocation starts a goroutine and returns a channel handle
  buffered to exactly one result. The handle carries a *thunk*: an
  `async func f() -> T` returns `chan func() T` (`chan func()` when it returns
  nothing), and `await call` / `await handle` lowers to `(<-handle)()`. A
  `return v` publishes `func() T { return v }` (a void body publishes
  `func() {}` when it finishes, so awaiting it never deadlocks). A deferred
  `recover()` in the goroutine publishes `func() T { panic(r) }` instead, so an
  exception raised in the async body is re-raised by the `await` and can be
  caught there. The same emitter is used for top-level functions, instance
  methods, and static methods, so receiver type arguments, private/static Go
  naming, and `Result[T]` payloads are preserved.

```lam
async func double(n: int) -> int {
    return n * 2
}
x: int = await double(21)
```

→

```go
func Double(n int) chan func() int {
    __lam_async_ch := make(chan func() int, 1)
    go func() {
        defer func() {
            if r := recover(); r != nil {
                __lamTask := lamAsyncTaskFailed(r)
                select { case __lam_async_ch <- func() int { lamAsyncTaskRetrieved(__lamTask); panic(r) }: default: lamAsyncTaskUnpublished(__lamTask) }
            }
        }()
        {
            var __lamAsyncV int = n * 2
            __lam_async_ch <- func() int { return __lamAsyncV }
        }
        return
    }()
    return __lam_async_ch
}

var x int = (<-Double(21))()
```
- A recovered exception is registered (`lamAsyncTaskFailed`: a `sync.Map`
  keyed by a fresh id, and a `*lamAsyncFailure` the thunk holds) until the
  thunk runs at an `await` (`lamAsyncTaskRetrieved`). When the thunk — so the
  handle — becomes unreachable first, a `runtime.AddCleanup` on the
  `lamAsyncFailure` prints the exception to stderr (`Task exception was never
  retrieved: ...`) and removes it, so a long-running program reports (and
  forgets) fire-and-forget failures as it goes. An exception raised after the
  result was published (the `default:` branch: the one-slot handle is full)
  is reported at once (`lamAsyncTaskUnpublished`), never registered. When
  some module of the program has an async callable, the main file defines
  the registry and `main` starts with `defer lamAsyncReportUnretrieved()`,
  which reports the failures still registered when `main` returns (exactly
  once each: `LoadAndDelete`).
- `await` on an operand typed `interface{}` (an element of a `list[any]`) is
  a Lam error (semantic checker, and transpiler for imported modules).
- User-facing channel operations belong in `lamconcurrency.Channel`; actor queues
  compose it through `lamactor.Mailbox`. Both expose blocking `send` / `receive`,
  immediate `offer` / `poll`, and awaitable `asyncSend` / `asyncReceive` methods
  with explicit `Result` outcomes. Their raw Go channels remain runtime
  boundaries rather than leaking into callers' `go!` blocks.

## External Go modules

The compiler synthesizes a temporary `go.mod`, injects the applicable pinned
versions, and runs `go mod tidy` after writing generated source. Pins come from
the reached stdlib modules, the project's `lamlib.toml` `[go-deps]`, and
resolved package pins in `lamlib.lock.toml`; project and lockfile pins take
precedence over compiler defaults.

This is how `lamarray` pulls in **gonum** (`gonum.org/v1/gonum/mat`,
`floats`, `stat`) for BLAS-accelerated dense linear algebra without requiring
users to maintain a `go.mod`. The relevant flow:

1. The library `.lam` file declares imports inside a `go! { import (...) }`
   block. Stdlib dependencies are pinned by the compiler; third-party package
   authors declare external modules under `[go-deps]` in `lamlib.toml`.
2. `lamc` writes generated Go to a temporary directory, invokes `go mod init`,
   injects the selected `require` directives, then runs `go mod tidy`. Missing
   modules may be downloaded through the configured Go proxy and cached in the
   normal Go module cache.
3. `go build` runs against the populated module with the same module and build
   caches as hand-written Go code.

For network-free builds, materialize Lam dependencies with `lamc install
--frozen --offline` and pre-populate the Go module cache (or configure the Go
toolchain for offline use). The package-manager flag governs Lam package
fetches; it does not turn an empty Go module cache into a vendored build.

Raw Go remains an escape hatch, so some invalid programs can still fail in
the Go toolchain. Lammergeier preserves `//line` provenance for generated Go
and reports those failures with Lam source snippets for both the main file and
imported Lam modules. The regression tests intentionally inject a bad `go!`
declaration in each location and assert the final diagnostic points at the
original `.lam` line.

### Fuzz and generated-Go contracts

The local unit gate includes deterministic random-program fuzz tests for
broad Lam-to-Go lowering. They generate nested anonymous list/dict/set values,
classes, defaults, lambdas, comprehensions, membership checks, chained
comparisons, ternaries, numeric expressions, and imported typed contexts. The
suite has three layers:

1. compile and run generated Lam programs;
2. compile deeper programs that stress nested typed literals;
3. write `lamc --emit-go` output to a fresh Go module, run `gofmt`, and
   compile it with `go test ./...`.

When a generated Lam program unexpectedly fails to emit or build, the fuzz
helper keeps the original source and also attempts a simple line-based shrink
that preserves the same diagnostic signal. The failure message prints the
reduced numbered source so the next regression can be promoted into a focused
`.lam` case quickly.

### Stdlib Go-module pins

Third-party Go modules that the Lam stdlib itself depends on are
listed with frozen versions in
`compiler/stdlib_go_deps.lam` (`StdlibGoDeps.pins()`). Examples: `lamdb`
blank-imports `modernc.org/sqlite`, `lamcrypto` imports
`golang.org/x/crypto/bcrypt`, while `lamenv` reaches into
`github.com/BurntSushi/toml` and `gopkg.in/yaml.v3`. External packages own
their pins: `@lam/vulture/ws-plugin`, for example, declares
`github.com/gorilla/websocket` in its `lamlib.toml`.
Each entry is a `<go_module_path> = "<v…>"` pair sorted by
module path for diff stability.

`GoPins.collect` in `compiler/build_pipeline.lam` selects defaults for the
stdlib modules reached by the import graph through
`StdlibGoDeps.pinModules()`, then
layers project-side pins (from `lamlib.toml` `[go-deps]` and
`lamlib.lock.toml` `[go_pins.*]`) on top. Project pins win over stdlib pins via
Go's MVS rule (the higher version is selected), so users can upgrade an
individual stdlib transitive without forking the compiler. Reached stdlib
modules remain reproducible without adding unrelated requirements to a small
program's `go.mod`.

Updating a pin: bump the entry in `StdlibGoDeps.pins()`, update the
stdlib library's `go!` block if the new module API changed, rebuild the
compiler (`sh scripts/build-compiler.sh`) and run the regression suite.
The file's header comment carries the checklist.

## F-string concatenation

`_fstring_concat_to_go` (`compiler/transpiler_part3.lam`) lowers an
f-string to a Go string concatenation when every slot is free of format
specs and of one of these kinds, chosen per slot:

| Slot                                                      | Go                    |
|-----------------------------------------------------------|-----------------------|
| certain `str` (see below)                                 | the value             |
| certain `int` / `bool`                                    | `strconv.Itoa(x)` / `strconv.FormatBool(x)` |
| type hint `string` (`_expr_go_type_hint`), not certain    | `lamSlotText(x)`      |
| `html` / `xml` / `json`                                   | `lamValueText(x)` (lamjson) |

Any other slot (float, generic `T`, `any`,
collections, objects, a format spec) keeps `fmt.Sprintf` for the whole
f-string. The literal parts are copied as they are in the `fmt.Sprintf`
format string, without the `%%` escaping (an f-string without slots is a
plain Go string literal).

"Certain" (`_certain_go_type`) is decided from declarations only, never from
a type hint (hints are best effort and an unannotated variable's hint can
be wrong; a wrong `string` hint in `"a" + x` is a Go build error, where
`fmt.Sprintf("%v")` accepted anything): a string literal or nested
f-string; a variable emitted with an explicit Go type — a parameter, an
annotated local (`var x string = ...`), a global, a const, a static field,
a local hoisted before a branch or loop — tracked in `_typed_decls`, which
`_declare_var` clears for every new declaration and `_push_scope` /
`_pop_scope` scope like `declared_vars`; a field of `self` or of such a
variable (the struct field's type); a call of a function, static method or
method (of `self` or such a variable) declared `-> str` / `int` / `bool` in
every overload (not async, not generic); `str(x)` and
`len(x)`; a `str` method on a certain `str` (`lamstrings`); a slice of a
certain `str`; `+` of certain `str` values; a ternary of two certain values
of one type. `str(x)` uses the same rule.

`lamSlotText` is defined once, in the main file, when the program or one of
its libraries uses it (`_SLOT_TEXT_RUNTIME_GO`, `_lib_uses_slot_text`):

```go
func lamSlotText[T any](v T) string {
    if s, ok := any(v).(string); ok {
        return s
    }
    return fmt.Sprint(v)
}
```

Generic, so a `string` argument is not converted to an `interface{}` that
escapes: the string case allocates nothing (a `func(v interface{})` like
`lamValueText` boxes a string argument on the heap, 16 bytes, because the
fallback passes it to fmt). Any other value is formatted as `%v` formats it
(`fmt.Sprint` of one operand), so a hint that was wrong still gives the
same text.

Go evaluates the calls of an expression left to right, so each slot is
evaluated once and the calls run in source order, as with `fmt.Sprintf`'s
arguments. (When a call changes a variable that another slot reads, Go
leaves the order of that read unspecified, in both lowerings.)

## Built-in string methods → `lamstrings`

`"hello".toUpper()`, `s.split(",")`, `parts.join("/")` and
friends don't lower to inline `strings.X` Go calls. The
dispatcher in `compiler/transpiler_part3.lam` (`funccallToGoInner`;
search for `tp3StringMethodCall`) emits a call into the `lamstrings`
standard library instead. The Lam-side method names match the
`lamstrings.Strings` static-method names verbatim —
`"hi".toUpper()` and `Strings.toUpper("hi")` are spelled the
same way and dispatch to the same Go function:

| Lam call                  | Go emission                            |
|---------------------------|----------------------------------------|
| `"…".toUpper()`           | `Strings_toUpper("…")`                 |
| `"…".toLower()`           | `Strings_toLower("…")`                 |
| `s.trim()`                | `Strings_trim(s)`                      |
| `s.trimLeft()` / `(set)`  | `Strings_trimLeft(s, " \t\n")` / `(set)` |
| `s.trimRight()` / `(set)` | `Strings_trimRight(s, " \t\n")` / `(set)` |
| `s.replace(o, n)`         | `Strings_replace(s, o, n)`             |
| `s.split(sep)`            | `Strings_split(s, sep)`                |
| `sep.join(parts)`         | `Strings_join(parts, sep)`             |
| `s.startsWith(p)`         | `Strings_startsWith(s, p)`             |
| `s.endsWith(p)`           | `Strings_endsWith(s, p)`               |
| `s.index(sub)`            | `Strings_index(s, sub)`                |
| `s.count(sub)`            | `Strings_count(s, sub)`                |
| `s.contains(sub)`         | `Strings_contains(s, sub)`             |
| `s.title()`               | `Strings_title(s)`                     |
| `tpl.format(*args)`       | `Strings_format(tpl, *args)`           |

Two consequences worth understanding:

1. **`lamstrings` is the single source of truth.** Tweaking how
   `.toUpper()` behaves (Unicode handling, normalisation rules)
   means editing `Strings.toUpper` in `lib/lamstrings.lam`. The
   compiler doesn't carry an inline copy of the lowering.
2. **The compiler driver auto-injects `lamstrings`.** A textual
   scan over the preprocessed source (in
   `compile_lam` and inside the library worklist) appends
   `lamstrings` to `_lam_imports` whenever any of the dispatched
   names appears in a `.<method>(` position. The injection runs
   for both the user file *and* every transitively-imported
   stdlib library, so `prefix_parser.lam` calling `source.split(" ")`
   gets `Strings_split` resolved without having to write
   `from lamstrings import Strings` itself. False positives —
   say a user class with a `.contains()` method — are harmless:
   the dispatcher falls back to user-method lowering whenever
   the receiver is a known class instance, and the unused
   `Strings_*` symbols get dropped by Go's linker.

The "needs at least one argument" guard still applies: a bare
`qb.count()` on an unknown receiver shape skips the
`Strings_count(o, " ")` lowering and falls through to user-method
dispatch so the build doesn't silently emit nonsense.

Any other method on a receiver whose Go type is `string` would lower to
`s.Method(...)`, which Go rejects. The semantic checker reports it for the
compiled file; because `lamc build` does not run the checker on imported
modules, the transpiler reports the same `error[member]` diagnostic
(`_check_str_receiver_method`) for every module, with the Lam idiom
(`label.substring(0, 2)` → slicing `label[0:2]`). Such lowering-time
diagnostics are collected per module and raised as one
`TranspileDiagnosticError` (`compiler/diagnostics.lam`), which the driver
prints like semantic errors, with the module's own source snippet. The same
mechanism reports `return Result.Ok(x)` where `x` is a `Result` and the
function's payload is a concrete non-`Result` type
(`_check_result_ok_return`), which would otherwise panic on `unwrap()`.

## Lam-side abstractions over Go primitives

Several stdlib classes are thin Lam wrappers around Go runtime types.
The pattern is consistent: a single `any`-typed field holds the raw Go
value, and every method casts to the concrete type before calling
through:

| Lam class                     | Go backing                          | Field name |
|-------------------------------|-------------------------------------|------------|
| `lamarray.Array`              | `[]float64`                         | `Data`     |
| `lamarray.Matrix`             | `*gonum.org/v1/gonum/mat.Dense`     | `Dense`    |
| `@lam/vulture.Server`         | `*http.Server` (+ `[]any` route table) | `RawSrv`   |
| `lamcache.LruCache`           | `*container/list.List` + map        | `Lst`/`Idx`|
| `lamcache.TtlCache`           | `map[any]*ttlEntry`                 | `Idx`      |
| `lamconcurrency.Channel`      | `*lamChannel` (data + close signal) | `Ch`       |
| `lamconcurrency.WaitGroup`    | `*sync.WaitGroup`                   | `Wg`       |
| `lamdatastructures.Heap`      | `*container/heap` adapter           | `Inner`    |

When debugging a stdlib module, that field is a good first place to
inspect — the Lam method bodies usually do little more than typecheck
inputs and forward to the underlying Go API.

## Profile-guided optimisation

`lamc build --go-pgo cpu.pprof` passes the CPU profile to `go build -pgo`
(an absolute path: the build runs in its own work directory), which inlines
and devirtualizes the hot calls the profile shows (Go's PGO; typically a
few percent). A program writes its profile with `runtime/pprof` in a `go!`
block (a server can also serve `net/http/pprof`):

```lammergeier
go! {
    import "os"
    import "runtime/pprof"
}

func work() -> int {
    total: int = 0
    for i in range(1000000) {
        total += i % 7
    }
    return total
}

func main() {
    go! {
        if path := os.Getenv("CPU_PROFILE"); path != "" {
            if f, err := os.Create(path); err == nil {
                pprof.StartCPUProfile(f)
                defer pprof.StopCPUProfile()
            }
        }
    }
    print(work())
}
```

```text
$ lamc build main.lam -o app && CPU_PROFILE=cpu.pprof ./app
$ lamc build main.lam -o app --go-pgo cpu.pprof
```

## Limitations and pitfalls

- **Multi-line function calls:** calls may break after `(` and after
  comma-separated arguments, with an optional trailing comma before
  `)`. Positional and keyword arguments use the same semantics as
  single-line calls.
- **Implicit conversions:** integer ↔ float conversions are explicit through
  `int()` and `float()`. String parsing uses a payload-typed `Conv.parse`
  Result overload rather than an implicit numeric conversion.
- **Reserved words:** identifiers colliding with Go keywords (e.g.
  `range`) get an underscore suffix; prefer `range_` in API designs.
- **Multiple try/catch in one function:** the current lowering shares a
  single `defer recover()` per function, so two consecutive try/catch
  blocks won't both fire. Wrap each `try` in its own helper if you
  need independent recovery sites.
- **F-string slots are parsed on their own:** the lexer sees an f-string
  as one token. Before parsing, `compiler/fstrings.lam` replaces each
  delimiter quote *inside a slot* (`f"{d["k"]}"`) with a private-use
  character (same length, so lines and columns do not move) so the lexer
  and the line-based passes see one literal; the slot splitter restores
  it, finds each slot's end and format spec outside nested strings and
  brackets, and every slot expression is parsed and lowered (and checked)
  like ordinary code (`fstrings.parse_slot`: a slot that does not parse as
  written, a lambda with a block body, goes through the statement
  preprocessing first, which adds the `;` before its `}`). The format spec
  becomes a Go verb (`fstrings.fstring_spec_to_go`: Go verbs as written,
  Python's `<` / `>` alignment as the `-` flag / a width); specs with no
  verb are semantic errors. The formatter applies the same protection.
- **Lam `int(s)` is a Go type-conversion, not a parser:** parse a whole string
  with an explicitly typed Result, for example `parsed: Result[int] =
  Conv.parse(s)`, or call `strconv.Atoi(s)` from a `go!` block. `Conv.parse`
  reports malformed input rather than silently defaulting. `s[i]` is a
  one-character `str`, so `int(s[i])` parses that character; its code point
  is `ord(s[i])`.
- **Walrus (`name := expr`) binds locally:** the lowering wraps the
  binding in an IIFE, so the introduced name is *not* visible in the
  surrounding scope. Use `:=` only when the value of the expression
  is what you need; for a binding that survives, use a regular
  assignment statement.
- **Decorators are parsed but unsupported:** the grammar has
  `@decorator` / `@decorator(args)` forms before functions and
  classes, but the semantic checker rejects them before emission.
  `@private func f() { ... }` is rejected with a hint to use
  `private func f() { ... }`.
- **`nonlocal` is validated before emission:** it resolves one unambiguous
  binding in an enclosing function and rejects missing bindings, declarations
  outside a nested function, ambiguous redeclarations, and writes to outer
  `const` values. Valid declarations emit no Go statement because Go closures
  already capture the resolved local by reference. Module-level state should be
  touched via `global` instead.

## Where to look when something breaks

1. `compiler/preprocessor.lam` – go! extraction or inline go! expressions.
2. `compiler/transpiler_part9.lam` – funcdef / classdef / interfacedef
   signatures, constructor emission.
3. `compiler/transpiler_part6.lam`, `transpiler_part7.lam` – control flow,
   assignments, try/except, with statements, for-else / while-else.
4. `compiler/transpiler_part2.lam` .. `transpiler_part5.lam` – method-call
   rewriting, map/filter lowerings, builtins, f-string transformation,
   default-argument filling.
5. `compiler/transpiler_part8.lam` – name mangling, type mapping, param
   parsing.
6. `compiler/lsp.lam` – LSP server (parsing reuses the same Lark grammar
   and preprocessor pipeline, so most parse-side fixes show up there
   automatically; symbol extraction has its own AST walker plus a
   regex fallback for partial documents).

After changing a module of `compiler/`, rebuild the compiler with
`sh scripts/build-compiler.sh` before running the tests: they use
`build/lamc` through the `./lamc` launcher.
