import pytest

from interviewer.code_map import SIGNATURE_LENGTH, code_map, read_module


def _symbols(path: str, text: str) -> list[tuple[int, int, str]]:
    module = read_module(path, text.encode(), text.count("\n"))
    assert not module.has_errors
    return [(symbol.line, symbol.depth, symbol.signature) for symbol in module.symbols]


def test_python() -> None:
    text = '''"""Doc with def fake(): in it."""
import os

@decorated
class Café(Base):
    limit = 3

    @property
    async def size(
        self,
        unit: str = "é",
    ) -> int:
        def inner(): ...

    class Nested:
        def deep(self): ...

if os.name == "nt":
    def windows(): ...
else:
    def other(): ...
try:
    def tried(): ...
except ImportError:
    def failed(): ...
type Pair = tuple[int, int]
'''
    assert _symbols("a/b.PY", text) == [
        (5, 0, "class Café(Base)"),
        (9, 1, 'async def size(self, unit: str = "é") -> int'),
        (15, 1, "class Nested"),
        (16, 2, "def deep(self)"),
        (19, 0, "def windows()"),
        (21, 0, "def other()"),
        (23, 0, "def tried()"),
        (25, 0, "def failed()"),
        (26, 0, "type Pair = tuple[int, int]"),
    ]


TYPESCRIPT = """// function fake() {}
import { x } from "y";
export default class Store<T> extends Base implements Thing {
  private items: T[] = [];
  constructor(private size: number) { super(); }
  get first(): T { return this.items[0]; }
  onClick = async (event: Event) => { };
}
export abstract class Shape { abstract area(): number; }
export interface Thing { name: string; find(id: string): T; }
export type Id = string | number;
export enum Color { Red }
namespace Tools { export function help(): void {} }
export const add = (a: number, b: number): number => a + b, LIMIT = 10;
const hidden = 5;
function* numbers() { function inner() {} }
const Shop = class { open() {} };
"""


def test_typescript() -> None:
    assert _symbols("a.ts", TYPESCRIPT) == [
        (3, 0, "class Store<T> extends Base implements Thing"),
        (5, 1, "constructor(private size: number)"),
        (6, 1, "get first(): T"),
        (7, 1, "onClick = async (event: Event)"),
        (9, 0, "abstract class Shape"),
        (9, 1, "abstract area(): number"),
        (10, 0, "interface Thing"),
        (10, 1, "find(id: string): T"),
        (11, 0, "type Id"),
        (12, 0, "enum Color"),
        (13, 0, "namespace Tools"),
        (13, 1, "function help(): void"),
        (14, 0, "add = (a: number, b: number): number"),
        (14, 0, "LIMIT"),
        (16, 0, "function* numbers()"),
        (17, 0, "Shop = class"),
        (17, 1, "open()"),
    ]


@pytest.mark.parametrize("name", ["a.tsx", "a.jsx", "a.js"])
def test_markup_in_javascript(name: str) -> None:
    text = "export const App = () => <p>Hi</p>;\nfunction Page() { return <App />; }\n"
    assert _symbols(name, text) == [(1, 0, "App = ()"), (2, 0, "function Page()")]


OBJECTS = """const store = { get(id) { return id; }, save: (id) => id, size: 3 };
const data = { a: 1, b: { c: 2 } };
const api = { users: { list: async () => [] }, data: { d: 1 } };
export default { name: "Page", setup() {}, methods: { open: function () {} } };
module.exports = { run() {} };
exports.stop = function (now) {};
Store.prototype.load = () => 1;
count = 5;
"""


@pytest.mark.parametrize("name", ["a.js", "a.ts"])
def test_functions_in_objects(name: str) -> None:
    assert _symbols(name, OBJECTS) == [
        (1, 0, "store"),
        (1, 1, "get(id)"),
        (1, 1, "save: (id)"),
        (3, 0, "api"),
        (3, 1, "users"),
        (3, 2, "list: async ()"),
        (4, 0, "setup()"),
        (4, 0, "methods"),
        (4, 1, "open: function ()"),
        (5, 0, "module.exports"),
        (5, 1, "run()"),
        (6, 0, "exports.stop = function (now)"),
        (7, 0, "Store.prototype.load = ()"),
    ]


def test_an_object_with_a_type_around_it() -> None:
    text = "export const a = { b() {} } as const;\nexport default ({ c() {} }) satisfies D;\n"
    assert _symbols("a.ts", text) == [(1, 0, "a"), (1, 1, "b()"), (2, 0, "c()")]


@pytest.mark.parametrize(
    ("path", "shown"),
    [
        ("pkg/__init__.py", "`pkg/__init__.py`"),
        ("[a](b).py", "`[a](b).py`"),
        ("a`b``c.py", "```a`b``c.py```"),
        ("`a.py", "`` `a.py ``"),
        ("a\nb.py", "`a\\nb.py`"),
    ],
)
def test_paths_are_shown_as_they_are(path: str, shown: str) -> None:
    assert f"\n## {shown}\n" in code_map([read_module(path, b"x\n", 1)])


@pytest.mark.parametrize(
    ("name", "line", "signature"),
    [
        ("a.go", "func (s *Store) Get(id int) string {", "func (s *Store) Get(id int) string"),
        ("a.go", "type Store struct {", "type Store struct"),
        ("a.rs", "    pub(crate) async fn load(&self) {", "pub(crate) async fn load(&self)"),
        ("a.rs", "impl Display for Store {", "impl Display for Store"),
        ("A.java", "public final class A extends B {", "public final class A extends B"),
        ("a.kt", "data class Point(val x: Int)", "data class Point(val x: Int)"),
        ("a.rb", "  def empty?", "def empty?"),
        ("a.cs", "namespace Shop.Orders;", "namespace Shop.Orders"),
        ("a.ps1", "function Get-Thing {", "function Get-Thing"),
    ],
)
def test_other_languages(name: str, line: str, signature: str) -> None:
    text = f"// class Fake {{\n{line}\n * class that does it\n  return object;\n"
    assert _symbols(name, text) == [(2, 0, signature)]


def test_a_file_with_errors_keeps_what_can_be_read() -> None:
    module = read_module("a.py", b"def good(): ...\n\nx = = (\n\nclass Also:\n    pass\n", 6)
    assert module.has_errors
    assert "def good()" in [symbol.signature for symbol in module.symbols]
    assert "Python, lines: 6, not fully understood: symbols may be missing\n" in code_map([module])


def test_generated_code() -> None:
    """Very deep code does not end in an error, and a very long line is cut short."""
    deep = "if (a) {} else " * 5000 + "{ function last() {} }"
    assert read_module("a.js", deep.encode(), 1).symbols[0].signature == "function last()"
    [symbol] = read_module("a.go", b"func f(" + b"a int, " * 9000 + b") {", 1).symbols
    assert len(symbol.signature) == SIGNATURE_LENGTH


def test_the_map() -> None:
    modules = [
        read_module("src/a.py", b"class A:\n    def b(self): ...\n", 2),
        read_module("src/c.py", b"print()\n", 1),
        read_module("run.sh", b"ls\n", 1),
    ]
    assert (
        code_map(modules)
        == """# Code map

The number before each symbol is its line in the file.

- Python: 2
- Shell: 1

## `src/a.py`

Python, lines: 2

```
     1  class A
     2    def b(self)
```

## `src/c.py`

Python, lines: 1

## `run.sh`

Shell, lines: 1
"""
    )
