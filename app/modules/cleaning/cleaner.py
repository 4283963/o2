from typing import List, Tuple, Dict, Any, Optional
from app.models.schemas import (
    TransactionRaw,
    TransactionCleaned,
    TransactionPendingReview,
)
from app.modules.cleaning.parser import get_parser
from app.modules.cleaning.currency_filter import CurrencyFilter


class DataCleaner:
    def __init__(self, currency_filter: Optional[CurrencyFilter] = None):
        self.currency_filter = currency_filter or CurrencyFilter()

    def process_file(
        self, file_content: bytes, filename: str
    ) -> Tuple[List[TransactionCleaned], Dict[str, Any]]:
        parser = get_parser(filename)
        raw_transactions = parser.parse(file_content, filename)
        cleaned_transactions = self.clean_transactions(raw_transactions)

        stats = self._calculate_stats(raw_transactions, cleaned_transactions)

        return cleaned_transactions, stats

    def clean_transactions(
        self, raw_transactions: List[TransactionRaw]
    ) -> List[TransactionCleaned]:
        cleaned = []

        for raw in raw_transactions:
            try:
                txn = self._clean_single_transaction(raw)
                cleaned.append(txn)
            except Exception as e:
                try:
                    raw_data = raw.model_dump()
                    fallback = TransactionCleaned(
                        **raw_data,
                        is_valid=False,
                        invalid_reason=f"解析异常: {str(e)}",
                        needs_review=True,
                        review_reason=f"数据格式异常，原始错误: {str(e)}",
                        review_category="parse_error",
                    )
                except Exception:
                    fallback = TransactionCleaned(
                        transaction_date=getattr(raw, "transaction_date", None),
                        transaction_no=getattr(raw, "transaction_no", None),
                        description=getattr(raw, "description", None),
                        debit=0.0,
                        credit=0.0,
                        currency=getattr(raw, "currency", None),
                        exchange_rate=1.0,
                        balance=getattr(raw, "balance", None),
                        counterparty=getattr(raw, "counterparty", None),
                        remark=getattr(raw, "remark", None),
                        raw_data=getattr(raw, "raw_data", {}),
                        is_valid=False,
                        invalid_reason=f"解析异常: {str(e)}",
                        needs_review=True,
                        review_reason=f"数据格式异常，原始错误: {str(e)}",
                        review_category="parse_error",
                        amount_cny=0.0,
                    )
                cleaned.append(fallback)

        cleaned_sorted = sorted(
            [t for t in cleaned if t.transaction_date],
            key=lambda x: x.transaction_date or ""
        )
        cleaned_sorted.extend([t for t in cleaned if not t.transaction_date])

        return cleaned_sorted

    def _clean_single_transaction(self, raw: TransactionRaw) -> TransactionCleaned:
        cleaned = TransactionCleaned(**raw.model_dump())

        try:
            if not cleaned.currency and cleaned.description:
                cleaned.currency = self.currency_filter.detect_currency(cleaned.description)
            if not cleaned.currency and cleaned.remark:
                cleaned.currency = self.currency_filter.detect_currency(cleaned.remark)
        except Exception:
            pass

        try:
            cleaned.currency = self.currency_filter.normalize_currency(cleaned.currency)
        except Exception:
            if cleaned.currency:
                cleaned.currency = cleaned.currency.strip().upper()

        is_valid, reason = self._validate_transaction(cleaned)
        cleaned.is_valid = is_valid
        cleaned.invalid_reason = reason

        if not is_valid and "非人民币" in (reason or ""):
            currency_class, normalized = self.currency_filter.classify_currency(cleaned.currency)

            if currency_class == "unrecognized":
                cleaned.needs_review = True
                cleaned.review_reason = f"无法识别的币种: {cleaned.currency}"
                cleaned.review_category = "unrecognized_currency"
            elif currency_class == "foreign_exotic":
                cleaned.needs_review = True
                cleaned.review_reason = f"非主流小币种: {normalized or cleaned.currency}"
                cleaned.review_category = "exotic_currency"
            else:
                cleaned.needs_review = False
                cleaned.review_reason = None
                cleaned.review_category = None

        if cleaned.is_valid:
            try:
                cleaned.amount_cny = self._calculate_amount_cny(cleaned)
            except Exception:
                cleaned.amount_cny = 0.0
        else:
            cleaned.amount_cny = 0.0

        return cleaned

    def _validate_transaction(self, txn: TransactionCleaned) -> Tuple[bool, Optional[str]]:
        try:
            debit = float(txn.debit or 0)
            credit = float(txn.credit or 0)
        except (ValueError, TypeError):
            return False, "金额格式异常"

        txn.debit = abs(debit) if debit < 0 else debit
        txn.credit = abs(credit) if credit < 0 else credit

        if txn.debit == 0 and txn.credit == 0:
            return False, "借贷方金额均为0"

        if txn.debit != 0 and txn.credit != 0:
            if abs(txn.debit) > 0.01 and abs(txn.credit) > 0.01:
                return False, "借贷方同时有非零金额"

        if self.currency_filter.is_foreign_currency(txn.currency):
            return False, f"非人民币币种: {txn.currency}"

        return True, None

    def _calculate_amount_cny(self, txn: TransactionCleaned) -> float:
        try:
            rate = float(txn.exchange_rate or 1.0)
        except (ValueError, TypeError):
            rate = 1.0

        if self.currency_filter.is_cny(txn.currency):
            rate = 1.0

        try:
            net_amount = float(txn.credit or 0) - float(txn.debit or 0)
            return round(net_amount * rate, 2)
        except (ValueError, TypeError):
            return 0.0

    def filter_cny_only(self, transactions: List[TransactionCleaned]) -> List[TransactionCleaned]:
        return [t for t in transactions if t.is_valid and self.currency_filter.is_cny(t.currency)]

    def get_pending_review_transactions(
        self, transactions: List[TransactionCleaned]
    ) -> List[TransactionPendingReview]:
        pending = []
        for txn in transactions:
            if txn.needs_review or (
                not txn.is_valid
                and "非人民币" in (txn.invalid_reason or "")
                and txn.currency
                and not self.currency_filter.is_known_foreign_currency(txn.currency)
                and not self.currency_filter.is_cny(txn.currency)
            ):
                review_txn = TransactionPendingReview(
                    transaction_date=txn.transaction_date,
                    transaction_no=txn.transaction_no,
                    description=txn.description,
                    debit=txn.debit,
                    credit=txn.credit,
                    currency=txn.currency,
                    balance=txn.balance,
                    counterparty=txn.counterparty,
                    review_reason=txn.review_reason or txn.invalid_reason or "待核验",
                    review_category=txn.review_category or "unknown",
                    raw_data=txn.raw_data,
                )
                pending.append(review_txn)
        return pending

    def _calculate_stats(
        self,
        raw: List[TransactionRaw],
        cleaned: List[TransactionCleaned]
    ) -> Dict[str, Any]:
        valid = [t for t in cleaned if t.is_valid]
        invalid = [t for t in cleaned if not t.is_valid]
        filtered_out = [t for t in cleaned if not t.is_valid and "非人民币" in (t.invalid_reason or "")]
        cny_valid = self.filter_cny_only(cleaned)
        pending_review = self.get_pending_review_transactions(cleaned)

        return {
            "total_raw": len(raw),
            "total_cleaned": len(cleaned),
            "valid_count": len(valid),
            "invalid_count": len(invalid),
            "filtered_out_foreign": len(filtered_out),
            "cny_valid_count": len(cny_valid),
            "pending_review_count": len(pending_review),
            "currencies_found": list(set(t.currency for t in cleaned if t.currency)),
        }
