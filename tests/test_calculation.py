import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app.models.schemas import (
    TransactionRaw,
    TransactionCleaned,
    AccountSet,
    CalculationFormula,
)
from app.modules.calculation.formula_engine import FormulaEngine
from app.modules.calculation.balance_calculator import BalanceCalculator, ReportGenerator
from app.modules.cleaning.cleaner import DataCleaner


class TestFormulaEngine:
    def setup_method(self):
        self.engine = FormulaEngine()
        self.transaction = TransactionCleaned(
            transaction_date=datetime(2026, 5, 1),
            debit=500.0,
            credit=1500.0,
            balance=1000.0,
            currency="CNY",
            exchange_rate=1.0,
            amount_cny=1000.0,
        )

    def test_default_formula(self):
        result = self.engine.evaluate(None, self.transaction)
        assert result == 1000.0

    def test_custom_formula(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="credit - debit",
        )
        result = self.engine.evaluate(formula, self.transaction)
        assert result == 1000.0

    def test_formula_with_functions(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="abs(credit - debit) * 2",
        )
        result = self.engine.evaluate(formula, self.transaction)
        assert result == 2000.0

    def test_formula_with_percentage(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="(credit - debit) * 0.995",
        )
        result = self.engine.evaluate(formula, self.transaction)
        assert abs(result - 995.0) < 0.001

    def test_formula_with_short_variables(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="c - d",
        )
        result = self.engine.evaluate(formula, self.transaction)
        assert result == 1000.0

    def test_validate_valid_formula(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="credit - debit + round(balance, 2)",
        )
        assert self.engine.validate_formula(formula) is True

    def test_validate_invalid_formula(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="__import__('os').system('rm -rf /')",
        )
        assert self.engine.validate_formula(formula) is False

    def test_validate_formula_with_unknown_function(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="evil_func(credit)",
        )
        assert self.engine.validate_formula(formula) is False

    def test_safe_eval_prevents_code_execution(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="__import__('os').system('echo hacked')",
        )
        with pytest.raises(ValueError):
            self.engine.evaluate(formula, self.transaction)

    def test_formula_with_context(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试公式",
            expression="credit - debit - fee",
        )
        context = {"fee": 50.0}
        result = self.engine.evaluate(formula, self.transaction, context)
        assert result == 950.0

    def test_get_available_formulas(self):
        formulas = self.engine.get_available_formulas()
        assert len(formulas) >= 4
        formula_ids = [f.formula_id for f in formulas]
        assert "default" in formula_ids
        assert "absolute" in formula_ids


class TestBalanceCalculator:
    def setup_method(self):
        self.calculator = BalanceCalculator()
        self.account_set = AccountSet(
            account_id="ACC001",
            account_name="测试账户",
            initial_balance=0.0,
        )

    def test_calculate_balances_simple(self):
        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                balance=1000.0,
                currency="CNY",
                is_valid=True,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 2),
                debit=300.0,
                credit=0.0,
                balance=700.0,
                currency="CNY",
                is_valid=True,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 3),
                debit=0.0,
                credit=500.0,
                balance=1200.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        calculated = self.calculator.calculate_balances(
            transactions, self.account_set
        )

        assert len(calculated) == 3
        assert calculated[0].calculated_balance == 1000.0
        assert calculated[1].calculated_balance == 700.0
        assert calculated[2].calculated_balance == 1200.0
        assert calculated[0].diff_amount == 0.0
        assert calculated[1].diff_amount == 0.0
        assert calculated[2].diff_amount == 0.0

    def test_calculate_balances_with_discrepancy(self):
        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                balance=1005.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        calculated = self.calculator.calculate_balances(
            transactions, self.account_set
        )

        assert calculated[0].calculated_balance == 1000.0
        assert calculated[0].diff_amount == -5.0
        assert abs(calculated[0].diff_percentage + 0.4975) < 0.001

    def test_calculate_balances_with_custom_formula(self):
        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                balance=1000.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        formula = CalculationFormula(
            formula_id="with_fee",
            formula_name="含手续费",
            expression="credit - debit - 2",
        )

        calculated = self.calculator.calculate_balances(
            transactions, self.account_set, formula
        )

        assert calculated[0].calculated_balance == 998.0
        assert calculated[0].diff_amount == -2.0

    def test_calculate_balances_with_initial_balance(self):
        account = AccountSet(
            account_id="ACC001",
            account_name="测试账户",
            initial_balance=5000.0,
        )

        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                balance=6000.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        calculated = self.calculator.calculate_balances(transactions, account)

        assert calculated[0].calculated_balance == 6000.0

    def test_calculate_balances_filters_foreign(self):
        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                is_valid=True,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 2),
                debit=0.0,
                credit=500.0,
                currency="USD",
                is_valid=False,
                invalid_reason="非人民币币种: USD",
            ),
        ]

        calculated = self.calculator.calculate_balances(
            transactions, self.account_set
        )

        assert len(calculated) == 1
        assert calculated[0].currency == "CNY"

    def test_daily_balances(self):
        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                is_valid=True,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 2),
                debit=300.0,
                credit=0.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        calculated = self.calculator.calculate_balances(
            transactions, self.account_set
        )

        daily = self.calculator.calculate_daily_balances(calculated)

        assert len(daily) == 2
        assert daily["2026-05-01"] == 1000.0
        assert daily["2026-05-02"] == 700.0


class TestReportGenerator:
    def setup_method(self):
        self.generator = ReportGenerator()
        self.account_set = AccountSet(
            account_id="ACC001",
            account_name="测试账户",
            initial_balance=0.0,
        )
        self.transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                transaction_no="TXN001",
                description="货款收入",
                debit=0.0,
                credit=10000.0,
                balance=10000.0,
                currency="CNY",
                is_valid=True,
                amount_cny=10000.0,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 2),
                transaction_no="TXN002",
                description="办公用品支出",
                debit=1500.0,
                credit=0.0,
                balance=8500.0,
                currency="CNY",
                is_valid=True,
                amount_cny=-1500.0,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 3),
                transaction_no="TXN003",
                description="跨境汇款(USD)",
                debit=0.0,
                credit=3200.0,
                balance=11700.0,
                currency="USD",
                is_valid=False,
                invalid_reason="非人民币币种: USD",
            ),
        ]

    def test_generate_report(self):
        report = self.generator.generate_report(
            self.transactions, self.account_set
        )

        assert report is not None
        assert report.total_transactions == 3
        assert report.valid_transactions == 2
        assert report.filtered_out_transactions == 1
        assert report.opening_balance == 0.0
        assert report.closing_balance_calculated == 8500.0
        assert len(report.transactions) == 2

    def test_generate_report_with_custom_formula(self):
        formula = CalculationFormula(
            formula_id="with_fee",
            formula_name="含手续费",
            expression="credit - debit - 2",
            description="每笔扣2元手续费",
        )

        report = self.generator.generate_report(
            self.transactions, self.account_set, formula
        )

        assert report.formula_used.formula_id == "with_fee"
        assert report.closing_balance_calculated == 8496.0
        assert report.total_diff == -4.0

    def test_generate_report_with_initial_balance(self):
        account = AccountSet(
            account_id="ACC001",
            account_name="测试账户",
            initial_balance=5000.0,
        )

        report = self.generator.generate_report(self.transactions, account)

        assert report.opening_balance == 5000.0
        assert report.closing_balance_calculated == 13500.0

    def test_export_report_to_dict(self):
        report = self.generator.generate_report(
            self.transactions, self.account_set
        )

        report_dict = self.generator.export_report_to_dict(report)

        assert "report_id" in report_dict
        assert "account_set" in report_dict
        assert "transactions" in report_dict
        assert report_dict["valid_transactions"] == 2

    def test_export_report_to_json(self):
        report = self.generator.generate_report(
            self.transactions, self.account_set
        )

        json_str = self.generator.export_report_to_json(report)

        assert '"report_id"' in json_str
        assert '"valid_transactions": 2' in json_str

    def test_get_summary(self):
        report = self.generator.generate_report(
            self.transactions, self.account_set
        )

        summary = self.generator.get_summary(report)

        assert summary["report_id"] == report.report_id
        assert summary["valid_transactions"] == 2
        assert summary["filtered_out_foreign"] == 1
        assert summary["closing_balance"] == 8500.0
        assert summary["has_discrepancy"] is False

    def test_get_summary_with_discrepancy(self):
        formula = CalculationFormula(
            formula_id="test",
            formula_name="测试",
            expression="credit - debit - 100",
        )

        report = self.generator.generate_report(
            self.transactions, self.account_set, formula
        )

        summary = self.generator.get_summary(report)

        assert summary["has_discrepancy"] is True

    def test_generate_report_invalid_formula(self):
        formula = CalculationFormula(
            formula_id="invalid",
            formula_name="无效公式",
            expression="__import__('os')",
        )

        report = self.generator.generate_report(
            self.transactions, self.account_set, formula
        )

        assert report is not None
        assert report.valid_transactions == 0
        assert report.pending_review_count > 0
        assert len(report.pending_review_transactions) > 0
        assert "报告生成异常" in (report.remarks or "")
        assert "无效的计算公式" in (report.remarks or "")

    def test_generate_report_empty_transactions(self):
        report = self.generator.generate_report([], self.account_set)

        assert report.total_transactions == 0
        assert report.valid_transactions == 0
        assert report.opening_balance == 0.0
        assert report.closing_balance_calculated == 0.0
        assert len(report.transactions) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
