"""Evaluador seguro de fórmulas de KPI.

Las fórmulas las escriben personas (o las propone la IA), así que se analizan y
se recorren con una lista cerrada de operaciones. Nunca se ejecutan con `eval`.

Un operando desconocido hace desconocido el resultado: un KPI sin datos no vale
cero, no vale nada (docs/05 §1).
"""

from __future__ import annotations

import ast
import difflib
import math
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

MAX_LENGTH = 400
_MAX_NODES = 120

Value = float | None


class FormulaError(ValueError):
    """La fórmula no es válida. El mensaje se muestra al usuario tal cual."""


def _apply(function: Callable[..., float]) -> Callable[..., Value]:
    def wrapped(*args: Value) -> Value:
        known = [a for a in args if a is not None]
        return function(*known) if len(known) == len(args) else None

    return wrapped


def _coalesce(*args: Value) -> Value:
    return next((a for a in args if a is not None), None)


def _round(value: float, digits: float = 0) -> float:
    return round(value, int(digits))


_FUNCTIONS: dict[str, tuple[Callable[..., Value], int, int]] = {
    "min": (_apply(min), 2, 8),
    "max": (_apply(max), 2, 8),
    "abs": (_apply(abs), 1, 1),
    "round": (_apply(_round), 1, 2),
    "coalesce": (_coalesce, 1, 8),
}
FUNCTION_NAMES = (*_FUNCTIONS, "si")

_BINARY: dict[type[ast.operator], Callable[[float, float], Value]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b if b != 0 else None,
}
_COMPARE: dict[type[ast.cmpop], Callable[[float, float], bool]] = {
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
}


@dataclass(frozen=True, slots=True)
class Formula:
    source: str
    names: frozenset[str]
    tree: ast.expr


def parse_formula(source: str, known: Collection[str]) -> Formula:
    """Valida la fórmula contra el catálogo de métricas."""
    text = source.strip()
    if not text:
        raise FormulaError("La fórmula está vacía.")
    if len(text) > MAX_LENGTH:
        raise FormulaError(f"La fórmula supera los {MAX_LENGTH} caracteres.")
    try:
        tree = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise FormulaError("La fórmula no está bien escrita. Revisa paréntesis y signos.") from exc
    if sum(1 for _ in ast.walk(tree)) > _MAX_NODES:
        raise FormulaError("La fórmula es demasiado compleja.")

    names: set[str] = set()
    _validate(tree, set(known), names)
    return Formula(source=text, names=frozenset(names), tree=tree)


def _validate(node: ast.expr, known: set[str], names: set[str]) -> None:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise FormulaError("Solo se admiten números y métricas.")
        return
    if isinstance(node, ast.Name):
        if node.id not in known:
            near = difflib.get_close_matches(node.id, known, n=1, cutoff=0.6)
            hint = f" ¿Querías decir «{near[0]}»?" if near else ""
            raise FormulaError(f"La métrica «{node.id}» no existe.{hint}")
        names.add(node.id)
        return
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        _validate(node.left, known, names)
        _validate(node.right, known, names)
        return
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        _validate(node.operand, known, names)
        return
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        _validate_call(node, node.func.id, known, names)
        return
    raise FormulaError(
        f"Operación no admitida. Usa + - * / y las funciones {', '.join(FUNCTION_NAMES)}."
    )


def _validate_call(node: ast.Call, name: str, known: set[str], names: set[str]) -> None:
    if name == "si":
        if len(node.args) != 3 or not isinstance(node.args[0], ast.Compare):
            raise FormulaError("Se escribe si(condición, valor, valor). Ejemplo: si(ac > 0, ev, 0)")
        condition = node.args[0]
        if len(condition.ops) != 1 or type(condition.ops[0]) not in _COMPARE:
            raise FormulaError("La condición solo admite una comparación: > >= < <= == !=")
        for part in (condition.left, condition.comparators[0], *node.args[1:]):
            _validate(part, known, names)
        return
    if name not in _FUNCTIONS:
        raise FormulaError(f"La función «{name}» no existe. Hay: {', '.join(FUNCTION_NAMES)}.")
    _, low, high = _FUNCTIONS[name]
    if not low <= len(node.args) <= high:
        raise FormulaError(f"La función «{name}» no admite {len(node.args)} valores.")
    for arg in node.args:
        _validate(arg, known, names)


def evaluate(formula: Formula, values: Mapping[str, Value]) -> Value:
    result = _evaluate(formula.tree, values)
    return result if result is not None and math.isfinite(result) else None


def _evaluate(node: ast.expr, values: Mapping[str, Value]) -> Value:
    if isinstance(node, ast.Constant):
        return float(node.value)  # type: ignore[arg-type]
    if isinstance(node, ast.Name):
        return values.get(node.id)
    if isinstance(node, ast.UnaryOp):
        operand = _evaluate(node.operand, values)
        if operand is None:
            return None
        return -operand if isinstance(node.op, ast.USub) else operand
    if isinstance(node, ast.BinOp):
        left, right = _evaluate(node.left, values), _evaluate(node.right, values)
        if left is None or right is None:
            return None
        return _BINARY[type(node.op)](left, right)
    assert isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    if node.func.id == "si":
        condition = node.args[0]
        assert isinstance(condition, ast.Compare)
        left = _evaluate(condition.left, values)
        right = _evaluate(condition.comparators[0], values)
        if left is None or right is None:
            return None
        branch = node.args[1] if _COMPARE[type(condition.ops[0])](left, right) else node.args[2]
        return _evaluate(branch, values)
    function = _FUNCTIONS[node.func.id][0]
    return function(*(_evaluate(a, values) for a in node.args))
