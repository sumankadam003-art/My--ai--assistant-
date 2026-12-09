"""Safe arithmetic evaluator for the calculator Toolbox package.

No eval/exec, imports, names, attributes, or function calls are accepted.
This module is not loaded by the current catalogue-only Toolbox foundation.
"""
import ast
import math
import operator


_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_MAX_NODES = 64
_MAX_ABS_RESULT = 1e100


def _evaluate(node):
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        value = node.value
    elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _evaluate(node.left)
        right = _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent is outside the supported range.")
        value = _BINARY_OPERATORS[type(node.op)](left, right)
    elif isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        value = _UNARY_OPERATORS[type(node.op)](_evaluate(node.operand))
    else:
        raise ValueError("Expression contains an unsupported operation.")

    if isinstance(value, complex) or not math.isfinite(float(value)) or abs(value) > _MAX_ABS_RESULT:
        raise ValueError("Calculation result is outside the supported range.")
    return value


def run(arguments):
    if not isinstance(arguments, dict):
        raise ValueError("Calculator arguments must be an object.")
    expression = arguments.get("expression")
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 256:
        raise ValueError("A non-empty expression of at most 256 characters is required.")
    try:
        tree = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > _MAX_NODES:
            raise ValueError("Expression is too complex.")
        result = _evaluate(tree)
    except (SyntaxError, ZeroDivisionError, OverflowError) as exc:
        raise ValueError("Expression could not be calculated.") from exc
    return {"result": result}
