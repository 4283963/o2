import io
import re
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd
import pdfplumber

from app.models.schemas import TransactionRaw


class BaseParser:
    def parse(self, file_content: bytes, filename: str) -> List[TransactionRaw]:
        raise NotImplementedError


class ExcelParser(BaseParser):
    DATE_PATTERNS = [
        r"\d{4}-\d{2}-\d{2}",
        r"\d{4}/\d{2}/\d{2}",
        r"\d{2}-\d{2}-\d{4}",
        r"\d{2}/\d{2}/\d{4}",
        r"\d{8}",
    ]

    AMOUNT_PATTERN = r"-?\d+\.?\d*"

    HEADER_MAPPINGS = {
        "transaction_date": ["交易日期", "日期", "date", "transaction date", "记账日期"],
        "transaction_no": ["交易流水号", "流水号", "交易号", "transaction no", "id"],
        "description": ["摘要", "交易摘要", "描述", "description", "备注"],
        "debit": ["借方金额", "支出", "付出", "debit", "支出金额"],
        "credit": ["贷方金额", "收入", "存入", "credit", "收入金额"],
        "balance": ["余额", "账户余额", "balance"],
        "currency": ["币种", "货币", "currency", "币别"],
        "counterparty": ["对方账户名", "对方户名", "交易对手", "counterparty"],
        "remark": ["附言", "用途", "remark"],
        "exchange_rate": ["汇率", "exchange rate"],
    }

    def parse(self, file_content: bytes, filename: str) -> List[TransactionRaw]:
        transactions = []
        file_like = io.BytesIO(file_content)

        try:
            df = pd.read_excel(file_like, engine="openpyxl")
            df = self._clean_dataframe(df)
            column_mapping = self._detect_columns(df.columns)

            for idx, row in df.iterrows():
                transaction = self._row_to_transaction(row, column_mapping)
                if transaction:
                    transaction.raw_data = row.to_dict()
                    transactions.append(transaction)
        except Exception as e:
            raise ValueError(f"Excel解析失败: {str(e)}")

        return transactions

    def _clean_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.dropna(how="all")
        df.columns = [str(col).strip().lower() for col in df.columns]
        return df

    def _detect_columns(self, columns: List[str]) -> Dict[str, str]:
        mapping = {}
        for field, keywords in self.HEADER_MAPPINGS.items():
            for col in columns:
                if any(kw.lower() in col for kw in keywords):
                    mapping[field] = col
                    break
        return mapping

    def _row_to_transaction(
        self, row: pd.Series, column_mapping: Dict[str, str]
    ) -> Optional[TransactionRaw]:
        txn = TransactionRaw()

        for field, col in column_mapping.items():
            if col not in row or pd.isna(row[col]):
                continue

            value = row[col]

            if field == "transaction_date":
                txn.transaction_date = self._parse_date(value)
            elif field in ["debit", "credit", "balance", "exchange_rate"]:
                setattr(txn, field, self._parse_amount(value))
            else:
                setattr(txn, field, str(value).strip())

        if txn.transaction_date is None and not txn.description:
            return None

        return txn

    def _parse_date(self, value: Any) -> Optional[datetime]:
        if isinstance(value, datetime):
            return value
        if isinstance(value, pd.Timestamp):
            return value.to_pydatetime()

        date_str = str(value).strip()
        for pattern in self.DATE_PATTERNS:
            match = re.search(pattern, date_str)
            if match:
                try:
                    date_str_clean = match.group(0).replace("/", "-")
                    if len(date_str_clean) == 8:
                        return datetime.strptime(date_str_clean, "%Y%m%d")
                    if date_str_clean.count("-") == 2:
                        parts = date_str_clean.split("-")
                        if len(parts[0]) == 4:
                            return datetime.strptime(date_str_clean, "%Y-%m-%d")
                        else:
                            return datetime.strptime(date_str_clean, "%d-%m-%Y")
                except (ValueError, TypeError):
                    continue
        return None

    def _parse_amount(self, value: Any) -> float:
        if pd.isna(value):
            return 0.0
        if isinstance(value, (int, float)):
            return float(value)

        value_str = str(value).strip()
        value_str = value_str.replace(",", "").replace("¥", "").replace("￥", "")
        match = re.search(self.AMOUNT_PATTERN, value_str)
        if match:
            try:
                return float(match.group(0))
            except (ValueError, TypeError):
                return 0.0
        return 0.0


class PDFParser(BaseParser):
    TRANSACTION_LINE_PATTERNS = [
        r"(\d{4}[-/]\d{2}[-/]\d{2})\s+(\S+)\s+(.+?)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)\s+(\w+)",
        r"(\d{8})\s+(\S*)\s+(.+?)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)\s+(\w+)",
        r"(\d{2}[-/]\d{2}[-/]\d{4})\s+(\S*)\s+(.+?)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)\s+(-?\d+\.?\d*)\s+(\w+)",
    ]

    def parse(self, file_content: bytes, filename: str) -> List[TransactionRaw]:
        transactions = []
        file_like = io.BytesIO(file_content)

        try:
            with pdfplumber.open(file_like) as pdf:
                all_text = ""
                for page in pdf.pages:
                    all_text += page.extract_text() or ""

                transactions = self._parse_text(all_text)
        except Exception as e:
            raise ValueError(f"PDF解析失败: {str(e)}")

        return transactions

    def _parse_text(self, text: str) -> List[TransactionRaw]:
        transactions = []
        lines = text.split("\n")

        for line in lines:
            line = line.strip()
            if not line:
                continue

            txn = self._parse_transaction_line(line)
            if txn:
                txn.raw_data = {"line_text": line}
                transactions.append(txn)

        return transactions

    def _parse_transaction_line(self, line: str) -> Optional[TransactionRaw]:
        for pattern in self.TRANSACTION_LINE_PATTERNS:
            match = re.match(pattern, line)
            if match:
                txn = TransactionRaw()
                date_str = match.group(1)
                txn.transaction_date = self._parse_date(date_str)
                txn.transaction_no = match.group(2)
                txn.description = match.group(3).strip()
                txn.debit = self._safe_float(match.group(4))
                txn.credit = self._safe_float(match.group(5))
                txn.balance = self._safe_float(match.group(6))
                txn.currency = match.group(7)
                return txn

        return None

    def _parse_date(self, date_str: str) -> Optional[datetime]:
        date_str = date_str.replace("/", "-")
        try:
            if len(date_str) == 8:
                return datetime.strptime(date_str, "%Y%m%d")
            if date_str.count("-") == 2:
                parts = date_str.split("-")
                if len(parts[0]) == 4:
                    return datetime.strptime(date_str, "%Y-%m-%d")
                else:
                    return datetime.strptime(date_str, "%d-%m-%Y")
        except (ValueError, TypeError):
            return None
        return None

    def _safe_float(self, value: str) -> float:
        try:
            return float(value.replace(",", ""))
        except (ValueError, TypeError):
            return 0.0


def get_parser(filename: str) -> BaseParser:
    if filename.lower().endswith((".xlsx", ".xls")):
        return ExcelParser()
    elif filename.lower().endswith(".pdf"):
        return PDFParser()
    else:
        raise ValueError(f"不支持的文件格式: {filename}")
