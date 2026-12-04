"""Every error code the API can answer with, read from its source (stdlib only; FR-UX-ERR-001).

Two kinds of code reach a screen (docs/09 §3):

- a *problem code*: the ``code`` of a problem+json answer (a ``DomainError`` class, or the
  ``code=`` given to it);
- a *field code*: the ``message_key`` of one entry of a 422's ``errors`` list, without its
  ``errors.`` (a ``ValidationFailed``, or a ``PydanticCustomError`` in a schema).

The reader follows a code through helper functions (``_invalid(field, code)``), constants,
conditional expressions and tables, and follows names from each route handler (with its
dependencies) to the places that raise. It knows no types: ``module.function`` and bare names
are exact, ``thing.method`` is every method of that name in the same module. So the routes of a
code are an upper bound. A code worked out at run time cannot be read; those places are returned
as ``dynamic``, and ``check_error_texts.py`` has to account for each of them.

    python scripts/api_error_codes.py      # every code with some of its routes
"""

from __future__ import annotations

import ast
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTTP = {"get", "post", "put", "patch", "delete"}
DOMAIN_ERROR = "app.core.errors:DomainError"
# Functions that say a refused INSERT or UPDATE in domain words.
DB_TRANSLATORS = {"translate_db_error", "_translate_state", "_db_errors", "_check_refusal"}
Values = tuple[set[str], set[str], bool]  # literals, parameters they come from, anything unread


@dataclass
class Module:
    name: str
    tree: ast.Module
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    constants: dict[str, ast.expr] = field(default_factory=dict)
    functions: dict[str, Unit] = field(default_factory=dict)
    classes: dict[str, ast.ClassDef] = field(default_factory=dict)
    methods: dict[str, list[Unit]] = field(default_factory=lambda: defaultdict(list))


@dataclass
class Unit:
    """A function, a method, or a class (its base classes and field validators)."""

    key: str
    module: Module
    node: ast.AST
    params: list[str] = field(default_factory=list)
    defaults: dict[str, ast.expr] = field(default_factory=dict)
    cls: str | None = None
    assigns: dict[str, list[ast.expr]] = field(default_factory=lambda: defaultdict(list))


@dataclass
class Codes:
    """``problem`` and ``fields``: code to the routes that may raise it, empty when the source
    does not say (a database constraint, a background step). ``dynamic``: places whose code is
    worked out at run time, as ``module:function (expression)``."""

    problem: dict[str, set[str]]
    fields: dict[str, set[str]]
    dynamic: set[str]


class Reader:
    def __init__(self, app: Path) -> None:
        self.modules: dict[str, Module] = {}
        self.units: dict[str, Unit] = {}
        self.errors: set[str] = {DOMAIN_ERROR}
        self.sinks: dict[tuple[str, str], set[str]] = {}  # (unit, parameter) to kinds
        self.raised: dict[str, set[tuple[str, str]]] = defaultdict(set)  # unit to (kind, code)
        self.dynamic: set[str] = set()
        self.calls: list[tuple[Unit, ast.Call]] = []
        self.made: dict[str, set[str]] = {}  # exception class to the codes it is made with
        for path in sorted(app.rglob("*.py")):
            if "devtools" not in path.parts:
                self._load(path, app)
        self._find_errors()
        self._follow()

    # --- reading the files --------------------------------------------------------------------

    def _load(self, path: Path, app: Path) -> None:  # noqa: PLR0912
        parts = list(path.relative_to(app.parent).with_suffix("").parts)
        is_package = parts[-1] == "__init__"
        if is_package:
            parts.pop()
        package = parts if is_package else parts[:-1]
        module = Module(".".join(parts), ast.parse(path.read_text(encoding="utf-8")))
        self.modules[module.name] = module
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    module.imports[a.asname or a.name.split(".")[0]] = (a.name, None)
            elif isinstance(node, ast.ImportFrom):
                up = package[: len(package) - node.level + 1] if node.level else []
                base = ".".join([*up, *([node.module] if node.module else [])])
                for a in node.names:
                    module.imports[a.asname or a.name] = (base, a.name)
        for stmt in module.tree.body:
            if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
                module.functions[stmt.name] = self._unit(module, stmt, None)
            elif isinstance(stmt, ast.ClassDef):
                module.classes[stmt.name] = stmt
                for sub in stmt.body:
                    if isinstance(sub, ast.FunctionDef | ast.AsyncFunctionDef):
                        module.methods[sub.name].append(self._unit(module, sub, stmt.name))
                key = f"{module.name}:{stmt.name}"
                self.units[key] = Unit(key, module, stmt, cls=stmt.name)
            else:
                for name, value in _assignments(stmt):
                    module.constants[name] = value

    def _unit(
        self, module: Module, node: ast.FunctionDef | ast.AsyncFunctionDef, cls: str | None
    ) -> Unit:
        args = node.args
        positional = [a.arg for a in [*args.posonlyargs, *args.args]]
        if cls is not None and positional[:1] in (["self"], ["cls"]):
            positional = positional[1:]
        unit = Unit(
            f"{module.name}:{cls + '.' if cls else ''}{node.name}",
            module,
            node,
            [*positional, *[a.arg for a in args.kwonlyargs]],
            dict(zip(reversed(positional), reversed(args.defaults), strict=False)),
            cls,
        )
        for a, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
            if default is not None:
                unit.defaults[a.arg] = default
        for sub in ast.walk(node):
            for name, value in _assignments(sub):
                unit.assigns[name].append(value)
        self.units[unit.key] = unit
        return unit

    # --- names --------------------------------------------------------------------------------

    def _lookup(self, module: str, name: str, depth: int = 0) -> tuple[str, str] | None:
        """(module, name) where the ``name`` seen in ``module`` is defined."""
        m = self.modules.get(module)
        if m is None or depth > 6:
            return None
        if name in m.functions or name in m.classes or name in m.constants:
            return module, name
        base, attr = m.imports.get(name, ("", None))
        return self._lookup(base, attr, depth + 1) if attr else None

    def _resolve(self, module: Module, expr: ast.AST) -> list[tuple[str, str]]:
        """What an expression may name: (module, name); a method is ``Class.name``."""
        if isinstance(expr, ast.Name):
            hit = self._lookup(module.name, expr.id)
            return [hit] if hit else []
        if not isinstance(expr, ast.Attribute):
            return []
        if isinstance(expr.value, ast.Name) and expr.value.id in module.imports:
            base, attr = module.imports[expr.value.id]
            full = f"{base}.{attr}" if attr else base
            if full in self.modules:
                hit = self._lookup(full, expr.attr)
                return [hit] if hit else []
        return [(module.name, f"{u.cls}.{expr.attr}") for u in module.methods.get(expr.attr, [])]

    # --- error classes ------------------------------------------------------------------------

    def _base(self, key: str) -> str:
        module, name = key.split(":")
        for base in self.modules[module].classes[name].bases:
            for a, b in self._resolve(self.modules[module], base):
                if f"{a}:{b}" in self.errors:
                    return f"{a}:{b}"
        return ""

    def _find_errors(self) -> None:
        before = 0
        while before != len(self.errors):
            before = len(self.errors)
            for m in self.modules.values():
                self.errors |= {f"{m.name}:{c}" for c in m.classes if self._base(f"{m.name}:{c}")}

    def _class_code(self, key: str) -> str | None:
        while key:
            module, name = key.split(":")
            for stmt in self.modules[module].classes[name].body:
                for target, value in _assignments(stmt):
                    if target == "code" and isinstance(value, ast.Constant):
                        return str(value.value)
            key = self._base(key)
        return None

    def _init(self, key: str) -> Unit | None:
        while key and key != DOMAIN_ERROR:
            module, name = key.split(":")
            unit = self.units.get(f"{module}:{name}.__init__")
            if unit is not None:
                return unit
            key = self._base(key)
        return None

    # --- what a code expression can be --------------------------------------------------------

    def _values(  # noqa: PLR0911, PLR0912 - one branch per kind of expression
        self, unit: Unit, node: ast.AST, seen: frozenset[str] = frozenset()
    ) -> Values:
        if isinstance(node, ast.Constant):
            return ({node.value} if isinstance(node.value, str) else set()), set(), False
        if isinstance(node, ast.IfExp):
            return self._union(unit, [node.body, node.orelse], seen)
        if isinstance(node, ast.BoolOp):
            return self._union(unit, node.values, seen)
        if isinstance(node, ast.JoinedStr):
            return self._fstring(unit, node, seen)
        if isinstance(node, ast.Name):
            if node.id in unit.params:
                return set(), {node.id}, False
            if node.id in unit.assigns:
                if node.id in seen:
                    return set(), set(), False
                return self._union(unit, unit.assigns[node.id], seen | {node.id})
        if isinstance(node, ast.Name | ast.Attribute):
            hits = [h for h in self._resolve(unit.module, node) if self._const(h) is not None]
            if hits:
                return self._union_consts(hits, seen)
            return self._caught(unit, node)
        if isinstance(node, ast.Subscript):
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int):
                return self._item(unit, node.value, node.slice.value, seen)
            return self._table(unit, node.value, seen)
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get":
                got = self._table(unit, func.value, seen)
                rest = self._union(unit, node.args[1:2], seen)
                return got[0] | rest[0], got[1] | rest[1], got[2] or rest[2]
            return self._returned(unit, func, seen)
        return set(), set(), True

    def _fstring(self, unit: Unit, node: ast.JoinedStr, seen: frozenset[str]) -> Values:
        holes = [p for p in node.values if isinstance(p, ast.FormattedValue)]
        if len(holes) != 1:
            return set(), set(), True
        at = node.values.index(holes[0])
        before = "".join(str(p.value) for p in node.values[:at] if isinstance(p, ast.Constant))
        after = "".join(str(p.value) for p in node.values[at + 1 :] if isinstance(p, ast.Constant))
        literals, params, unread = self._values(unit, holes[0].value, seen)
        # ``f"errors.{code}"``: the parameter carries the text in front (``\0`` before it).
        named = {f"{before}\0{p}" if "\0" not in p else p for p in params}
        return (
            {before + v + after for v in literals},
            named,
            unread or (bool(params) and after != ""),
        )

    def _caught(self, unit: Unit, node: ast.AST) -> Values:
        """``exc.code`` inside ``except SheetError as exc``: the codes that class is made with."""
        if not (isinstance(node, ast.Attribute) and node.attr in ("code", "reason")):
            return set(), set(), True
        out: Values = (set(), set(), True)
        for handler in ast.walk(unit.node):
            if not isinstance(handler, ast.ExceptHandler) or handler.type is None:
                continue
            if handler.name != getattr(node.value, "id", None):
                continue
            types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
            for t in types:
                for a, b in self._resolve(unit.module, t):
                    made = self._made_with(f"{a}:{b}")
                    out = out[0] | made, set(), out[2] and not made
        return out

    def _made_with(self, key: str) -> set[str]:
        if key not in self.made:
            self.made[key] = set()
            for unit, call in self.calls:
                first = call.args[0] if call.args else None
                if (
                    isinstance(first, ast.Constant)
                    and isinstance(first.value, str)
                    and any(f"{a}:{b}" == key for a, b in self._resolve(unit.module, call.func))
                ):
                    self.made[key].add(first.value)
        return self.made[key]

    def _item(self, unit: Unit, node: ast.AST, index: int, seen: frozenset[str]) -> Values:
        """Item ``index`` of a tuple read from a table (or the table itself, by position)."""
        if isinstance(node, ast.Name) and node.id in unit.assigns and node.id not in seen:
            out: Values = (set(), set(), False)
            for value in unit.assigns[node.id]:
                got = self._item(unit, value, index, seen | {node.id})
                out = out[0] | got[0], out[1] | got[1], out[2] or got[2]
            return out
        table = node
        if isinstance(node, ast.Subscript):
            table = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            table = node.func.value if node.func.attr == "get" else node
        for hit in self._resolve(unit.module, table):
            found = self._const(hit)
            if isinstance(found, ast.Dict):
                rows = [v.elts[index] for v in found.values if isinstance(v, ast.Tuple)]
                holder = Unit(f"{hit[0]}:{hit[1]}", self.modules[hit[0]], found)
                return self._union(holder, list(rows), seen)
        return set(), set(), True

    def _const(self, hit: tuple[str, str]) -> ast.expr | None:
        return self.modules[hit[0]].constants.get(hit[1])

    def _union_consts(self, hits: list[tuple[str, str]], seen: frozenset[str]) -> Values:
        out: Values = (set(), set(), False)
        for hit in hits:
            value, module = self._const(hit), self.modules[hit[0]]
            label = f"{hit[0]}:{hit[1]}"
            if value is None or label in seen:
                continue
            holder = Unit(label, module, module.tree)
            got = self._values(holder, value, seen | {label})
            out = out[0] | got[0], out[1] | got[1], out[2] or got[2]
        return out

    def _table(self, unit: Unit, node: ast.AST, seen: frozenset[str]) -> Values:
        """The values of a dictionary a code is read from."""
        options: list[ast.expr | None] = []
        if isinstance(node, ast.Dict):
            options = [node]
        elif isinstance(node, ast.Name) and node.id in unit.assigns:
            options = list(unit.assigns[node.id])
        else:
            options = [self._const(h) for h in self._resolve(unit.module, node)]
        tables = [o for o in options if isinstance(o, ast.Dict)]
        if not tables or len(tables) != len(options):
            return set(), set(), True
        return self._union(unit, [v for t in tables for v in t.values], seen)

    def _returned(self, unit: Unit, func: ast.AST, seen: frozenset[str]) -> Values:
        """What a helper returns, when it returns codes it names itself."""
        hits = [self.units.get(f"{a}:{b}") for a, b in self._resolve(unit.module, func)]
        out: set[str] = set()
        for hit in hits or [None]:
            if hit is None or isinstance(hit.node, ast.ClassDef):
                return set(), set(), True
            if hit.key in seen:
                continue
            for sub in ast.walk(hit.node):
                if isinstance(sub, ast.Return) and sub.value is not None:
                    literals, params, unread = self._values(hit, sub.value, seen | {hit.key})
                    if params or unread:
                        return set(), set(), True
                    out |= literals
        return out, set(), False

    def _union(
        self, unit: Unit, nodes: list[ast.expr] | list[ast.expr | None], seen: frozenset[str]
    ) -> Values:
        out: Values = (set(), set(), False)
        for node in nodes:
            if node is not None:
                got = self._values(unit, node, seen)
                out = out[0] | got[0], out[1] | got[1], out[2] or got[2]
        return out

    # --- following the codes ------------------------------------------------------------------

    def _note(self, unit: Unit, kind: str, code: str) -> None:
        code = code.removeprefix("errors.") if kind == "field" else code
        if code:
            self.raised[unit.key].add((kind, code))

    def _sink(self, unit: Unit, kind: str, node: ast.AST) -> bool:
        """``node`` is used as a code in ``unit``. True when that makes a parameter a code."""
        kind, _, front = kind.partition(":")
        literals, params, unread = self._values(unit, node)
        for literal in literals:
            self._note(unit, kind, front + literal)
        if unread:
            # Python 3.12 patch releases quote f-strings differently here: one kind of quotes, so
            # the same source gives the same key on every machine (FR-QA5-003).
            code = ast.unparse(node).replace('"', "'")
            self.dynamic.add(f"{unit.key} ({code})")
        new = False
        for named in params:
            before, _, param = named.rpartition("\0")
            kinds = self.sinks.setdefault((unit.key, param), set())
            new = new or f"{kind}:{front}{before}" not in kinds
            kinds.add(f"{kind}:{front}{before}")
            default = unit.defaults.get(param)
            if isinstance(default, ast.Constant) and isinstance(default.value, str):
                self._note(unit, kind, front + before + default.value)
        return new

    def _follow(self) -> None:
        functions = [u for u in self.units.values() if not isinstance(u.node, ast.ClassDef)]
        self.calls = [
            (u, n) for u in functions for n in ast.walk(u.node) if isinstance(n, ast.Call)
        ]
        for unit in functions:
            for node in ast.walk(unit.node):
                if isinstance(node, ast.Dict):
                    pairs = zip(node.keys, node.values, strict=True)
                    items = {k.value: v for k, v in pairs if isinstance(k, ast.Constant)}
                    if "field" in items and "message_key" in items:
                        self._sink(unit, "field", items["message_key"])
        changed = True
        while changed:
            changed = False
            for unit, call in self.calls:
                changed |= self._call(unit, call)

    def _call(self, unit: Unit, call: ast.Call) -> bool:
        func = call.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name == "PydanticCustomError" and call.args:
            return self._sink(unit, "field", call.args[0])
        changed = False
        for module, target in [] if name == "__init__" else self._resolve(unit.module, func):
            key = f"{module}:{target}"
            callee = self.units.get(key)
            if key in self.errors:
                changed |= self._error_call(unit, call, key)
            elif callee is not None:
                for param, value in _bind(callee, call):
                    for kind in sorted(self.sinks.get((key, param), ())):
                        changed |= self._sink(unit, kind, value)
        own = f"{unit.module.name}:{unit.cls}"
        if name == "__init__" and own in self.errors:  # super().__init__(..., code=code)
            for kw in call.keywords:
                if kw.arg == "code":
                    changed |= self._sink(unit, "problem", kw.value)
        return changed

    def _error_call(self, unit: Unit, call: ast.Call, key: str) -> bool:
        changed = False
        given: ast.AST | None = None
        init = self._init(key)
        for param, value in _bind(init, call) if init else []:
            for kind in sorted(self.sinks.get((init.key if init else "", param), ())):
                changed |= self._sink(unit, kind, value)
                given = value if kind.startswith("problem") else given
        for kw in call.keywords:
            if kw.arg == "code" and given is None:
                given = kw.value
                changed |= self._sink(unit, "problem", kw.value)
        # ``code=None`` and ``code=x or None`` keep the class's own code.
        own = self._class_code(key)
        if own and (given is None or not isinstance(given, ast.Constant) or given.value is None):
            self._note(unit, "problem", own)
        return changed

    # --- routes -------------------------------------------------------------------------------

    def routes(self) -> dict[str, str]:
        """``POST /api/v1/...`` to the handler's unit."""
        out: dict[str, str] = {}
        for m in self.modules.values():
            prefixes: dict[str, str] = {}
            for name, value in m.constants.items():
                if isinstance(value, ast.Call) and ast.unparse(value.func) == "APIRouter":
                    given = [k.value for k in value.keywords if k.arg == "prefix"]
                    known = [g.value for g in given if isinstance(g, ast.Constant)]
                    prefixes[name] = str(known[0]) if known else "/api/v1"
            for fn in m.functions.values():
                for dec in getattr(fn.node, "decorator_list", []):
                    if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
                        continue
                    router = getattr(dec.func.value, "id", "")
                    path = dec.args[0] if dec.args else None
                    if (
                        dec.func.attr in HTTP
                        and router in prefixes
                        and isinstance(path, ast.Constant)
                    ):
                        full = f"{prefixes[router]}{path.value!s}"
                        full = full if full.startswith("/api/") else f"/api/v1{full}"
                        out[f"{dec.func.attr.upper()} {full}"] = fn.key
        return out

    def edges(self) -> dict[str, set[str]]:
        """Unit to the units it names (calls, passes on, depends on, or uses as a type)."""
        out: dict[str, set[str]] = {}
        for unit in self.units.values():
            found: set[str] = set()
            own: list[ast.AST] = [unit.node]
            if isinstance(unit.node, ast.ClassDef):  # its methods are units of their own
                methods = (ast.FunctionDef, ast.AsyncFunctionDef)
                own = [*unit.node.bases, *(n for n in unit.node.body if not isinstance(n, methods))]
            todo: list[tuple[Module, ast.AST]] = [(unit.module, node) for node in own]
            seen: set[str] = set()
            while todo:
                module, tree = todo.pop()
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Name | ast.Attribute):
                        continue
                    for a, b in self._resolve(module, node):
                        key = f"{a}:{b}"
                        value = self.modules[a].constants.get(b)
                        if key in self.units:
                            found.add(key)
                        elif value is not None and key not in seen:
                            seen.add(key)
                            todo.append((self.modules[a], value))
            out[unit.key] = found
        return out


def _assignments(node: ast.AST) -> list[tuple[str, ast.expr]]:
    if (
        isinstance(node, ast.AnnAssign | ast.NamedExpr)
        and isinstance(node.target, ast.Name)
        and node.value is not None
    ):
        return [(node.target.id, node.value)]
    if not isinstance(node, ast.Assign):
        return []
    out: list[tuple[str, ast.expr]] = []
    for target in node.targets:
        if isinstance(target, ast.Name):
            out.append((target.id, node.value))
        elif isinstance(target, ast.Tuple):
            if isinstance(node.value, ast.Tuple):
                pairs = zip(target.elts, node.value.elts, strict=False)
                out += [(t.id, v) for t, v in pairs if isinstance(t, ast.Name)]
            else:  # code, message = TABLE[key]
                for i, t in enumerate(target.elts):
                    if isinstance(t, ast.Name):
                        out.append((t.id, ast.Subscript(node.value, ast.Constant(i), ast.Load())))
    return out


def _bind(callee: Unit, call: ast.Call) -> list[tuple[str, ast.expr]]:
    pairs = zip(callee.params, call.args, strict=False)
    out = [(p, a) for p, a in pairs if not isinstance(a, ast.Starred)]
    return out + [(k.arg, k.value) for k in call.keywords if k.arg and k.arg in callee.params]


def _package(unit: str) -> str:
    return ".".join(unit.partition(":")[0].split(".")[:2])


def _reached(reader: Reader, edges: dict[str, set[str]], handler: str) -> set[str]:
    """Units a route reaches. The methods of a class count only in the route's own package
    (``thing.method`` of another package is not followed), the constructor always."""
    seen, todo = {handler}, [handler]
    while todo:
        unit = todo.pop()
        new = set(edges.get(unit, set()))
        if isinstance(reader.units[unit].node, ast.ClassDef):
            same = _package(unit) == _package(handler)
            cls = unit.rpartition(":")[2]
            for name, methods in reader.units[unit].module.methods.items():
                if same or name in ("__init__", "__call__"):
                    new |= {m.key for m in methods if m.cls == cls}
        seen |= (fresh := new - seen)
        todo.extend(fresh)
    return seen


def collect(root: Path = ROOT) -> Codes:
    reader = Reader(root / "apps" / "api" / "app")
    edges = reader.edges()
    codes = Codes(defaultdict(set), defaultdict(set), reader.dynamic)
    reached: set[str] = set()
    for route, handler in reader.routes().items():
        for unit in _reached(reader, edges, handler):
            # One table of constraints serves every write of its module: which write breaks which
            # constraint is not in the source, so these codes get no route.
            if unit.rpartition(":")[2] in DB_TRANSLATORS:
                continue
            reached.add(unit)
            for kind, code in reader.raised.get(unit, ()):
                (codes.problem if kind == "problem" else codes.fields)[code].add(route)
    for unit, raised in reader.raised.items():
        if unit not in reached:
            for kind, code in raised:
                (codes.problem if kind == "problem" else codes.fields)[code].update(())
    return codes


if __name__ == "__main__":
    found = collect()
    for label, table in (("problem", found.problem), ("field", found.fields)):
        for code in sorted(table):
            some = " | ".join(sorted(table[code])[:4])
            sys.stdout.write(f"{label} {code} {len(table[code])} {some}\n")
    for place in sorted(found.dynamic):
        sys.stdout.write(f"dynamic {place}\n")
