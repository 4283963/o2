import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import pandas as pd
import io

from app.models.schemas import (
    TransactionRaw,
    TransactionCleaned,
    AccountSet,
    CalculationFormula,
)
from app.modules.cleaning.currency_filter import CurrencyFilter
from app.modules.cleaning.cleaner import DataCleaner
from app.modules.calculation.balance_calculator import ReportGenerator, BalanceCalculator


class TestCurrencyFilterExotic:
    def setup_method(self):
        self.filter = CurrencyFilter()

    def test_classify_currency_cny(self):
        category, normalized = self.filter.classify_currency("CNY")
        assert category == "cny"
        assert normalized == "CNY"

    def test_classify_currency_known_foreign(self):
        category, normalized = self.filter.classify_currency("USD")
        assert category == "foreign_known"
        assert normalized == "USD"

        category, normalized = self.filter.classify_currency("EUR")
        assert category == "foreign_known"
        assert normalized == "EUR"

    def test_classify_currency_exotic(self):
        category, normalized = self.filter.classify_currency("XBT")
        assert category == "foreign_exotic"
        assert normalized == "XBT"

        category, normalized = self.filter.classify_currency("USDT")
        assert category == "foreign_exotic"
        assert normalized == "USDT"

        category, normalized = self.filter.classify_currency("MMK")
        assert category == "foreign_exotic"
        assert normalized == "MMK"

    def test_classify_currency_unrecognized(self):
        category, normalized = self.filter.classify_currency("XYZ123")
        assert category == "unrecognized"
        assert normalized == "XYZ123"

        category, normalized = self.filter.classify_currency("外星币")
        assert category == "unrecognized"
        assert normalized == "外星币"

        category, normalized = self.filter.classify_currency("ABC")
        assert category == "unrecognized"
        assert normalized == "ABC"

    def test_classify_currency_empty(self):
        category, normalized = self.filter.classify_currency("")
        assert category == "unknown"
        assert normalized is None

        category, normalized = self.filter.classify_currency(None)
        assert category == "unknown"
        assert normalized is None

    def test_detect_currency_with_symbols(self):
        assert self.filter.detect_currency("金额 $1000") == "USD"
        assert self.filter.detect_currency("€500 欧元") == "EUR"
        assert self.filter.detect_currency("£200 英镑") == "GBP"
        assert self.filter.detect_currency("¥10000 日元") == "JPY"

    def test_is_exotic_currency(self):
        assert self.filter.is_exotic_currency("XBT") is True
        assert self.filter.is_exotic_currency("ETH") is True
        assert self.filter.is_exotic_currency("MMK") is True
        assert self.filter.is_exotic_currency("USD") is False
        assert self.filter.is_exotic_currency("CNY") is False


class TestDataCleanerExotic:
    def setup_method(self):
        self.cleaner = DataCleaner()

    def test_clean_transactions_with_exotic_currency(self):
        raw_transactions = [
            TransactionRaw(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                description="正常交易",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 2),
                debit=0.0,
                credit=500.0,
                currency="USD",
                description="美元交易",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 3),
                debit=0.0,
                credit=3200.0,
                currency="XBT",
                description="比特币交易",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 4),
                debit=0.0,
                credit=1500.0,
                currency="XYZ",
                description="未知币种交易",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 5),
                debit=0.0,
                credit=2000.0,
                currency="MMK",
                description="缅甸元交易",
            ),
        ]

        cleaned = self.cleaner.clean_transactions(raw_transactions)

        assert len(cleaned) == 5

        assert cleaned[0].is_valid is True
        assert cleaned[0].needs_review is False

        assert cleaned[1].is_valid is False
        assert cleaned[1].needs_review is False

        assert cleaned[2].is_valid is False
        assert cleaned[2].needs_review is True
        assert cleaned[2].review_category == "exotic_currency"
        assert "非主流小币种" in (cleaned[2].review_reason or "")

        assert cleaned[3].is_valid is False
        assert cleaned[3].needs_review is True
        assert cleaned[3].review_category == "unrecognized_currency"
        assert "无法识别的币种" in (cleaned[3].review_reason or "")

        assert cleaned[4].is_valid is False
        assert cleaned[4].needs_review is True
        assert cleaned[4].review_category == "exotic_currency"

    def test_clean_transactions_with_malformed_data(self):
        raw_transactions = [
            TransactionRaw(
                transaction_date=datetime(2026, 5, 1),
                debit="not_a_number",
                credit=1000.0,
                currency="CNY",
                description="异常金额格式",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 2),
                debit=500.0,
                credit="also_not_a_number",
                currency="CNY",
                description="另一个异常金额",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 3),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                description="正常交易",
            ),
        ]

        cleaned = self.cleaner.clean_transactions(raw_transactions)

        assert len(cleaned) == 3
        assert cleaned[0].is_valid is False
        assert "金额格式异常" in (cleaned[0].invalid_reason or "")
        assert cleaned[1].is_valid is False
        assert "金额格式异常" in (cleaned[1].invalid_reason or "")
        assert cleaned[2].is_valid is True

    def test_clean_transactions_with_negative_amounts(self):
        raw_transactions = [
            TransactionRaw(
                transaction_date=datetime(2026, 5, 1),
                debit=-500.0,
                credit=0.0,
                currency="CNY",
                description="负金额支出",
            ),
        ]

        cleaned = self.cleaner.clean_transactions(raw_transactions)

        assert len(cleaned) == 1
        assert cleaned[0].is_valid is True
        assert cleaned[0].debit == 500.0
        assert cleaned[0].amount_cny == -500.0

    def test_get_pending_review_transactions(self):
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
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 3),
                debit=0.0,
                credit=3200.0,
                currency="XBT",
                is_valid=False,
                invalid_reason="非人民币币种: XBT",
                needs_review=True,
                review_reason="非主流小币种: XBT",
                review_category="exotic_currency",
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 4),
                debit=0.0,
                credit=1500.0,
                currency="XYZ",
                is_valid=False,
                invalid_reason="非人民币币种: XYZ",
                needs_review=True,
                review_reason="无法识别的币种: XYZ",
                review_category="unrecognized_currency",
            ),
        ]

        pending = self.cleaner.get_pending_review_transactions(transactions)

        assert len(pending) == 2
        assert pending[0].currency == "XBT"
        assert pending[0].review_category == "exotic_currency"
        assert pending[1].currency == "XYZ"
        assert pending[1].review_category == "unrecognized_currency"

    def test_clean_transactions_exception_handling(self):
        class BadTransactionRaw(TransactionRaw):
            def model_dump(self, *args, **kwargs):
                raise ValueError("模拟数据异常")

        bad_raw = BadTransactionRaw(
            transaction_date=datetime(2026, 5, 1),
            debit=0.0,
            credit=1000.0,
        )

        try:
            cleaned = self.cleaner.clean_transactions([bad_raw])
            assert len(cleaned) == 1
            assert cleaned[0].is_valid is False
            assert cleaned[0].needs_review is True
            assert "解析异常" in (cleaned[0].invalid_reason or "")
        except Exception as e:
            pytest.fail(f"清洗过程不应该抛出异常: {e}")


class TestReportGeneratorExotic:
    def setup_method(self):
        self.generator = ReportGenerator()
        self.account_set = AccountSet(
            account_id="ACC001",
            account_name="测试账户",
            initial_balance=0.0,
        )

    def test_generate_report_with_pending_review(self):
        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                transaction_no="TXN001",
                description="正常收入",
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
                description="正常支出",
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
                description="比特币交易",
                debit=0.0,
                credit=3200.0,
                balance=11700.0,
                currency="XBT",
                is_valid=False,
                invalid_reason="非人民币币种: XBT",
                needs_review=True,
                review_reason="非主流小币种: XBT",
                review_category="exotic_currency",
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 4),
                transaction_no="TXN004",
                description="未知币种交易",
                debit=0.0,
                credit=5000.0,
                balance=16700.0,
                currency="XYZ",
                is_valid=False,
                invalid_reason="非人民币币种: XYZ",
                needs_review=True,
                review_reason="无法识别的币种: XYZ",
                review_category="unrecognized_currency",
            ),
        ]

        report = self.generator.generate_report(transactions, self.account_set)

        assert report.total_transactions == 4
        assert report.valid_transactions == 2
        assert report.pending_review_count == 2
        assert len(report.pending_review_transactions) == 2
        assert report.pending_review_transactions[0].review_category == "exotic_currency"
        assert report.pending_review_transactions[1].review_category == "unrecognized_currency"

    def test_generate_report_fallback_on_exception(self):
        class BadDataCleaner:
            def filter_cny_only(self, transactions):
                raise RuntimeError("模拟严重错误")

            def get_pending_review_transactions(self, transactions):
                return []

        generator = ReportGenerator(
            balance_calculator=BalanceCalculator()
        )
        generator.balance_calculator.data_cleaner = BadDataCleaner()

        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                transaction_no="TXN001",
                description="测试交易",
                debit=0.0,
                credit=10000.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        try:
            report = generator.generate_report(transactions, self.account_set)

            assert report is not None
            assert report.valid_transactions == 0
            assert report.pending_review_count == 1
            assert len(report.pending_review_transactions) == 1
            assert "报告生成异常" in (report.remarks or "")
            assert report.pending_review_transactions[0].review_category == "report_generation_error"
        except Exception as e:
            pytest.fail(f"报告生成不应该抛出异常: {e}")

    def test_calculate_balances_exception_handling(self):
        calculator = BalanceCalculator()

        class BadFormulaEngine:
            def evaluate(self, formula, txn, context=None):
                raise ValueError("公式计算异常")

            def validate_formula(self, formula):
                return True

            @property
            def default_formula(self):
                return CalculationFormula(
                    formula_id="default",
                    formula_name="标准",
                    expression="credit - debit",
                )

        calculator.formula_engine = BadFormulaEngine()

        transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                transaction_no="TXN001",
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        try:
            calculated = calculator.calculate_balances(
                transactions, self.account_set
            )

            assert len(calculated) == 1
            assert calculated[0].is_valid is False
            assert calculated[0].needs_review is True
            assert "计算异常" in (calculated[0].invalid_reason or "")
            assert calculated[0].review_category == "calculation_error"
        except Exception as e:
            pytest.fail(f"余额计算不应该抛出异常: {e}")


class TestProcessExoticExcel:
    def test_process_excel_with_exotic_currencies(self):
        cleaner = DataCleaner()

        data = {
            "交易日期": ["2026-05-01", "2026-05-02", "2026-05-03", "2026-05-04", "2026-05-05"],
            "交易流水号": ["TXN001", "TXN002", "TXN003", "TXN004", "TXN005"],
            "摘要": ["正常收入", "美元汇款", "比特币(XBT)", "外星币(ABC)", "缅甸元(MMK)"],
            "借方金额": [0.0, 0.0, 0.0, 0.0, 0.0],
            "贷方金额": [10000.0, 5000.0, 3200.0, 1500.0, 8000.0],
            "余额": [10000.0, 15000.0, 18200.0, 19700.0, 27700.0],
            "币种": ["CNY", "USD", "XBT", "ABC", "MMK"],
        }

        df = pd.DataFrame(data)
        buffer = io.BytesIO()
        df.to_excel(buffer, index=False)
        buffer.seek(0)

        cleaned, stats = cleaner.process_file(buffer.getvalue(), "test.xlsx")

        assert stats["total_raw"] == 5
        assert stats["cny_valid_count"] == 1
        assert stats["pending_review_count"] == 3

        pending = cleaner.get_pending_review_transactions(cleaned)
        assert len(pending) == 3

        currencies = [t.currency for t in pending]
        assert "XBT" in currencies
        assert "ABC" in currencies
        assert "MMK" in currencies

    def test_process_excel_with_malformed_amounts(self):
        cleaner = DataCleaner()

        data = {
            "交易日期": ["2026-05-01", "2026-05-02", "2026-05-03"],
            "交易流水号": ["TXN001", "TXN002", "TXN003"],
            "摘要": ["正常", "异常金额", "正常"],
            "借方金额": [0.0, "N/A", 1500.0],
            "贷方金额": [10000.0, 5000.0, 0.0],
            "余额": [10000.0, 15000.0, 13500.0],
            "币种": ["CNY", "CNY", "CNY"],
        }

        df = pd.DataFrame(data)
        buffer = io.BytesIO()
        df.to_excel(buffer, index=False)
        buffer.seek(0)

        try:
            cleaned, stats = cleaner.process_file(buffer.getvalue(), "test.xlsx")

            assert stats["total_raw"] == 3
            assert stats["valid_count"] >= 1
        except Exception as e:
            pytest.fail(f"处理异常金额不应该崩溃: {e}")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
