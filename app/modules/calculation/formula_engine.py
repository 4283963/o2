import ast
import operator
from typing import Dict, Any, Optional, Callable
from app.models.schemas import TransactionCleaned, CalculationFormula


class FormulaEngine:
    ALLOWED_FUNCTIONS = {
        "abs": abs,
        "round": round,
        "max": max,
        "min": min,
        "sum": sum,
    }

    ALLOWED_OPERATORS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }

    TRANSACTION_FIELDS = {
        "debit", "credit", "balance", "amount_cny",
        "exchange_rate", "d", "c", "b", "a", "r"
    }

    def __init__(self):
        self.default_formula = CalculationFormula(
            formula_id="default",
            formula_name="标准差额计算",
            expression="credit - debit",
            description="贷方金额 - 借方金额"
        )
        self._variable_cache: Dict[str, Any] = {}

    def evaluate(
        self,
        formula: Optional[CalculationFormula],
        transaction: TransactionCleaned,
        context: Optional[Dict[str, Any]] = None
    ) -> float:
        if formula is None:
            formula = self.default_formula

        expression = formula.expression
        variables = self._get_transaction_variables(transaction, context)

        try:
            result = self._safe_eval(expression, variables)
            return round(float(result), 4)
        except Exception as e:
            raise ValueError(f"公式计算失败: {str(e)}, 表达式: {expression}")

    def validate_formula(self, formula: CalculationFormula) -> bool:
        try:
            tree = ast.parse(formula.expression, mode="eval")
            self._validate_ast(tree)
            return True
        except (SyntaxError, ValueError):
            return False

    def _get_transaction_variables(
        self,
        transaction: TransactionCleaned,
        context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        variables = {
            "debit": transaction.debit or 0.0,
            "credit": transaction.credit or 0.0,
            "balance": transaction.balance or 0.0,
            "amount_cny": transaction.amount_cny or 0.0,
            "exchange_rate": transaction.exchange_rate or 1.0,
            "d": transaction.debit or 0.0,
            "c": transaction.credit or 0.0,
            "b": transaction.balance or 0.0,
            "a": transaction.amount_cny or 0.0,
            "r": transaction.exchange_rate or 1.0,
        }

        if context:
            variables.update(context)

        return variables

    def _safe_eval(self, expression: str, variables: Dict[str, Any]) -> Any:
        tree = ast.parse(expression, mode="eval")
        self._validate_ast(tree)
        return self._eval_node(tree.body, variables)

    def _validate_ast(self, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name) or node.func.id not in self.ALLOWED_FUNCTIONS:
                    raise ValueError(f"不允许的函数调用: {ast.dump(node)}")
            elif isinstance(node, ast.Name):
                if node.id not in self.ALLOWED_FUNCTIONS and node.id not in self.TRANSACTION_FIELDS:
                    pass
            elif isinstance(node, ast.BinOp):
                if type(node.op) not in self.ALLOWED_OPERATORS:
                    raise ValueError(f"不允许的操作符: {type(node.op).__name__}")
            elif isinstance(node, ast.UnaryOp):
                if type(node.op) not in self.ALLOWED_OPERATORS:
                    raise ValueError(f"不允许的一元操作符: {type(node.op).__name__}")

    def _eval_node(self, node: ast.AST, variables: Dict[str, Any]) -> Any:
        if isinstance(node, ast.Expression):
            return self._eval_node(node.body, variables)

        elif isinstance(node, ast.Constant):
            return node.value

        elif isinstance(node, ast.Name):
            if node.id in variables:
                return variables[node.id]
            elif node.id in self.ALLOWED_FUNCTIONS:
                return self.ALLOWED_FUNCTIONS[node.id]
            raise NameError(f"未定义的变量: {node.id}")

        elif isinstance(node, ast.BinOp):
            left = self._eval_node(node.left, variables)
            right = self._eval_node(node.right, variables)
            op_func = self.ALLOWED_OPERATORS[type(node.op)]
            return op_func(left, right)

        elif isinstance(node, ast.UnaryOp):
            operand = self._eval_node(node.operand, variables)
            op_func = self.ALLOWED_OPERATORS[type(node.op)]
            return op_func(operand)

        elif isinstance(node, ast.Call):
            func = self._eval_node(node.func, variables)
            args = [self._eval_node(arg, variables) for arg in node.args]
            keywords = {kw.arg: self._eval_node(kw.value, variables) for kw in node.keywords}
            return func(*args, **keywords)

        raise ValueError(f"不支持的AST节点类型: {type(node).__name__}")

    def get_available_formulas(self) -> list[CalculationFormula]:
        return [
            self.default_formula,
            CalculationFormula(
                formula_id="absolute",
                formula_name="绝对金额计算",
                expression="abs(credit - debit)",
                description="借贷方差额的绝对值"
            ),
            CalculationFormula(
                formula_id="with_fee",
                formula_name="含手续费计算",
                expression="credit - debit - 2",
                description="扣除2元手续费后的净额（跨境汇款常用）"
            ),
            CalculationFormula(
                formula_id="percentage",
                formula_name="百分比差额",
                expression="(credit - debit) * 0.995",
                description="扣除0.5%汇率损耗后的净额"
            ),
        ]
