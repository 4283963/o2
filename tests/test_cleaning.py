import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import pandas as pd
import io

from app.modules.cleaning.parser import ExcelParser, get_parser
from app.modules.cleaning.currency_filter import CurrencyFilter
from app.modules.cleaning.cleaner import DataCleaner
from app.models.schemas import TransactionRaw, TransactionCleaned


class TestCurrencyFilter:
    def setup_method(self):
        self.filter = CurrencyFilter()

    def test_is_cny_variants(self):
        assert self.filter.is_cny("CNY") is True
        assert self.filter.is_cny("RMB") is True
        assert self.filter.is_cny("人民币") is True
        assert self.filter.is_cny("cny") is True
        assert self.filter.is_cny("¥") is True

    def test_is_cny_with_context(self):
        assert self.filter.is_cny("CNY 人民币") is True
        assert self.filter.is_cny("金额(元)") is True

    def test_is_foreign_currency(self):
        assert self.filter.is_foreign_currency("USD") is True
        assert self.filter.is_foreign_currency("EUR") is True
        assert self.filter.is_foreign_currency("JPY") is True
        assert self.filter.is_foreign_currency("GBP") is True
        assert self.filter.is_foreign_currency("HKD") is True

    def test_is_not_foreign_currency(self):
        assert self.filter.is_foreign_currency("CNY") is False
        assert self.filter.is_foreign_currency("") is False
        assert self.filter.is_foreign_currency(None) is False

    def test_detect_currency_from_text(self):
        assert self.filter.detect_currency("货款 USD 1000") == "USD"
        assert self.filter.detect_currency("人民币货款") == "CNY"
        assert self.filter.detect_currency("EUR 500 设备款") == "EUR"

    def test_normalize_currency(self):
        assert self.filter.normalize_currency("rmb") == "CNY"
        assert self.filter.normalize_currency("人民币") == "CNY"
        assert self.filter.normalize_currency("usd") == "USD"
        assert self.filter.normalize_currency("  EUR  ") == "EUR"


class TestExcelParser:
    def setup_method(self):
        self.parser = ExcelParser()

    def test_parse_excel(self):
        data = {
            "交易日期": ["2026-05-01", "2026-05-02", "2026-05-03"],
            "交易流水号": ["TXN001", "TXN002", "TXN003"],
            "摘要": ["收入", "支出", "收入"],
            "借方金额": [0.0, 500.0, 0.0],
            "贷方金额": [1000.0, 0.0, 2000.0],
            "余额": [1000.0, 500.0, 2500.0],
            "币种": ["CNY", "CNY", "USD"],
        }
        df = pd.DataFrame(data)

        buffer = io.BytesIO()
        df.to_excel(buffer, index=False)
        buffer.seek(0)

        transactions = self.parser.parse(buffer.getvalue(), "test.xlsx")

        assert len(transactions) == 3
        assert transactions[0].transaction_date == datetime(2026, 5, 1)
        assert transactions[0].debit == 0.0
        assert transactions[0].credit == 1000.0
        assert transactions[0].currency == "CNY"
        assert transactions[2].currency == "USD"

    def test_parse_date_formats(self):
        assert self.parser._parse_date("2026-05-01") == datetime(2026, 5, 1)
        assert self.parser._parse_date("2026/05/01") == datetime(2026, 5, 1)
        assert self.parser._parse_date("20260501") == datetime(2026, 5, 1)
        assert self.parser._parse_date("01-05-2026") == datetime(2026, 5, 1)

    def test_parse_amount(self):
        assert self.parser._parse_amount("1,234.56") == 1234.56
        assert self.parser._parse_amount("¥5,000.00") == 5000.0
        assert self.parser._parse_amount("-100.50") == -100.5
        assert self.parser._parse_amount(1234) == 1234.0

    def test_detect_columns(self):
        columns = ["交易日期", "交易流水号", "摘要", "借方金额", "贷方金额", "余额", "币种"]
        mapping = self.parser._detect_columns(columns)

        assert "transaction_date" in mapping
        assert "debit" in mapping
        assert "credit" in mapping
        assert "currency" in mapping


class TestDataCleaner:
    def setup_method(self):
        self.cleaner = DataCleaner()

    def test_clean_transactions(self):
        raw_transactions = [
            TransactionRaw(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                description="货款收入",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 2),
                debit=500.0,
                credit=0.0,
                currency="USD",
                description="跨境汇款",
            ),
            TransactionRaw(
                transaction_date=datetime(2026, 5, 3),
                debit=0.0,
                credit=0.0,
                currency="CNY",
                description="无效交易",
            ),
        ]

        cleaned = self.cleaner.clean_transactions(raw_transactions)

        assert len(cleaned) == 3
        assert cleaned[0].is_valid is True
        assert cleaned[0].amount_cny == 1000.0
        assert cleaned[1].is_valid is False
        assert "非人民币" in (cleaned[1].invalid_reason or "")
        assert cleaned[2].is_valid is False
        assert "借贷方金额均为0" in (cleaned[2].invalid_reason or "")

    def test_filter_cny_only(self):
        cleaned = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                is_valid=True,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 2),
                debit=500.0,
                credit=0.0,
                currency="USD",
                is_valid=False,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 3),
                debit=0.0,
                credit=2000.0,
                currency="RMB",
                is_valid=True,
            ),
        ]

        filtered = self.cleaner.filter_cny_only(cleaned)

        assert len(filtered) == 2
        assert all(t.currency in ["CNY", "RMB"] for t in filtered)
        assert all(t.is_valid for t in filtered)

    def test_calculate_stats(self):
        raw = [TransactionRaw() for _ in range(5)]
        cleaned = [
            TransactionCleaned(is_valid=True, currency="CNY"),
            TransactionCleaned(is_valid=True, currency="CNY"),
            TransactionCleaned(is_valid=False, invalid_reason="非人民币币种: USD", currency="USD"),
            TransactionCleaned(is_valid=False, invalid_reason="借贷方金额均为0", currency="CNY"),
            TransactionCleaned(is_valid=True, currency="RMB"),
        ]

        stats = self.cleaner._calculate_stats(raw, cleaned)

        assert stats["total_raw"] == 5
        assert stats["valid_count"] == 3
        assert stats["invalid_count"] == 2
        assert stats["filtered_out_foreign"] == 1
        assert stats["cny_valid_count"] == 3

    def test_process_sample_file(self):
        sample_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "sample_data",
            "sample_statement.xlsx"
        )

        with open(sample_path, "rb") as f:
            content = f.read()

        cleaned, stats = self.cleaner.process_file(content, "sample_statement.xlsx")

        assert len(cleaned) == 10
        assert stats["total_raw"] == 10
        assert stats["cny_valid_count"] == 7
        assert stats["filtered_out_foreign"] == 3

        cny_transactions = self.cleaner.filter_cny_only(cleaned)
        assert len(cny_transactions) == 7


class TestGetParser:
    def test_get_excel_parser(self):
        parser = get_parser("test.xlsx")
        assert isinstance(parser, ExcelParser)

        parser = get_parser("test.xls")
        assert isinstance(parser, ExcelParser)

    def test_get_parser_unsupported_format(self):
        with pytest.raises(ValueError, match="不支持的文件格式"):
            get_parser("test.csv")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
