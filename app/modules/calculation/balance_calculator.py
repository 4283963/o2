from typing import List, Optional, Dict, Any
from datetime import datetime
import uuid

from app.models.schemas import (
    TransactionCleaned,
    TransactionCalculated,
    TransactionPendingReview,
    AccountSet,
    CalculationFormula,
    ReconciliationReport,
)
from app.modules.calculation.formula_engine import FormulaEngine
from app.modules.cleaning.cleaner import DataCleaner


class BalanceCalculator:
    def __init__(self, formula_engine: Optional[FormulaEngine] = None):
        self.formula_engine = formula_engine or FormulaEngine()
        self.data_cleaner = DataCleaner()

    def calculate_balances(
        self,
        transactions: List[TransactionCleaned],
        account_set: AccountSet,
        formula: Optional[CalculationFormula] = None,
        adjustment_rules: Optional[Dict[str, float]] = None,
        coefficient: Optional[float] = None,
    ) -> List[TransactionCalculated]:
        cny_transactions = self.data_cleaner.filter_cny_only(transactions)

        cny_transactions.sort(
            key=lambda x: (x.transaction_date or datetime.min, x.transaction_no or "")
        )

        calculated = []
        current_balance = account_set.initial_balance
        formula_expr = formula.expression if formula else "credit - debit"
        apply_coefficient = coefficient is not None and coefficient != 1.0

        for txn in cny_transactions:
            try:
                context = {}
                if adjustment_rules:
                    context.update(adjustment_rules)

                diff_amount = self.formula_engine.evaluate(formula, txn, context)

                if apply_coefficient:
                    diff_amount = diff_amount * coefficient

                current_balance = round(current_balance + diff_amount, 2)

                statement_balance = txn.balance if txn.balance is not None else current_balance
                balance_diff = current_balance - statement_balance
                diff_pct = (balance_diff / statement_balance * 100) if statement_balance != 0 else 0.0

                txn_data = txn.model_dump()
                txn_data.pop("is_valid", None)
                txn_data.pop("invalid_reason", None)
                txn_data.pop("needs_review", None)
                txn_data.pop("review_reason", None)
                txn_data.pop("review_category", None)

                calc_txn = TransactionCalculated(
                    **txn_data,
                    is_valid=True,
                    calculated_balance=current_balance,
                    diff_amount=round(balance_diff, 2),
                    diff_percentage=round(diff_pct, 4),
                    formula_used=formula_expr,
                )
                calculated.append(calc_txn)
            except Exception as e:
                try:
                    txn_data = txn.model_dump()
                    txn_data.pop("is_valid", None)
                    txn_data.pop("invalid_reason", None)
                    txn_data.pop("needs_review", None)
                    txn_data.pop("review_reason", None)
                    txn_data.pop("review_category", None)
                except Exception:
                    txn_data = {
                        "transaction_date": getattr(txn, "transaction_date", None),
                        "transaction_no": getattr(txn, "transaction_no", None),
                        "description": getattr(txn, "description", None),
                        "debit": getattr(txn, "debit", 0.0),
                        "credit": getattr(txn, "credit", 0.0),
                        "currency": getattr(txn, "currency", None),
                        "balance": getattr(txn, "balance", None),
                        "amount_cny": 0.0,
                    }

                fallback_txn = TransactionCalculated(
                    **txn_data,
                    is_valid=False,
                    invalid_reason=f"计算异常: {str(e)}",
                    needs_review=True,
                    review_reason=f"余额计算失败: {str(e)}",
                    review_category="calculation_error",
                    calculated_balance=current_balance,
                    diff_amount=0.0,
                    diff_percentage=0.0,
                    formula_used=formula_expr,
                )
                calculated.append(fallback_txn)

        return calculated

    def calculate_daily_balances(
        self, calculated_transactions: List[TransactionCalculated]
    ) -> Dict[str, float]:
        daily_balances: Dict[str, float] = {}

        for txn in calculated_transactions:
            if txn.transaction_date:
                date_key = txn.transaction_date.strftime("%Y-%m-%d")
                daily_balances[date_key] = txn.calculated_balance

        return daily_balances


class ReportGenerator:
    def __init__(self, balance_calculator: Optional[BalanceCalculator] = None):
        self.balance_calculator = balance_calculator or BalanceCalculator()

    def generate_report(
        self,
        transactions: List[TransactionCleaned],
        account_set: AccountSet,
        formula: Optional[CalculationFormula] = None,
        adjustment_rules: Optional[Dict[str, float]] = None,
        remarks: Optional[str] = None,
        coefficient: Optional[float] = None,
    ) -> ReconciliationReport:
        try:
            formula_to_use = formula or self.balance_calculator.formula_engine.default_formula

            if not self.balance_calculator.formula_engine.validate_formula(formula_to_use):
                raise ValueError(f"无效的计算公式: {formula_to_use.expression}")

            calculated_transactions = self.balance_calculator.calculate_balances(
                transactions, account_set, formula_to_use, adjustment_rules, coefficient
            )

            pending_review = self.balance_calculator.data_cleaner.get_pending_review_transactions(
                transactions
            )

            valid_count = len([t for t in calculated_transactions if t.is_valid])
            invalid_count = len([t for t in transactions if not t.is_valid])
            filtered_out = len(
                [t for t in transactions if not t.is_valid and "非人民币" in (t.invalid_reason or "")]
            )

            valid_calculated = [t for t in calculated_transactions if t.is_valid]

            opening_balance = account_set.initial_balance
            closing_calculated = (
                valid_calculated[-1].calculated_balance
                if valid_calculated
                else opening_balance
            )
            closing_statement = (
                valid_calculated[-1].balance
                if valid_calculated and valid_calculated[-1].balance is not None
                else None
            )

            total_diff = (
                closing_calculated - closing_statement
                if closing_statement is not None
                else 0.0
            )
            total_diff_pct = (
                (total_diff / closing_statement * 100)
                if closing_statement and closing_statement != 0
                else 0.0
            )

            report = ReconciliationReport(
                report_id=str(uuid.uuid4()),
                account_set=account_set,
                formula_used=formula_to_use,
                total_transactions=len(transactions),
                valid_transactions=valid_count,
                invalid_transactions=invalid_count,
                filtered_out_transactions=filtered_out,
                pending_review_count=len(pending_review),
                opening_balance=round(opening_balance, 2),
                closing_balance_calculated=round(closing_calculated, 2),
                closing_balance_statement=round(closing_statement, 2) if closing_statement is not None else None,
                total_diff=round(total_diff, 2),
                total_diff_percentage=round(total_diff_pct, 4),
                transactions=calculated_transactions,
                pending_review_transactions=pending_review,
                generated_at=datetime.now(),
                remarks=remarks,
            )

            return report

        except Exception as e:
            pending_review = []
            try:
                pending_review = self.balance_calculator.data_cleaner.get_pending_review_transactions(
                    transactions
                )
            except Exception:
                pass

            fallback_report = ReconciliationReport(
                report_id=str(uuid.uuid4()),
                account_set=account_set,
                formula_used=formula or self.balance_calculator.formula_engine.default_formula,
                total_transactions=len(transactions),
                valid_transactions=0,
                invalid_transactions=len(transactions),
                filtered_out_transactions=0,
                pending_review_count=len(pending_review) + len(transactions),
                opening_balance=account_set.initial_balance,
                closing_balance_calculated=account_set.initial_balance,
                closing_balance_statement=None,
                total_diff=0.0,
                total_diff_percentage=0.0,
                transactions=[],
                pending_review_transactions=self._create_fallback_pending_review(
                    transactions, pending_review, str(e)
                ),
                generated_at=datetime.now(),
                remarks=f"报告生成异常，所有交易已转入待核验。错误: {str(e)}",
            )

            return fallback_report

    def _create_fallback_pending_review(
        self,
        transactions: List[TransactionCleaned],
        existing_pending: List[TransactionPendingReview],
        error_msg: str,
    ) -> List[TransactionPendingReview]:
        existing_ids = {t.transaction_no for t in existing_pending if t.transaction_no}
        result = list(existing_pending)

        for txn in transactions:
            if txn.transaction_no and txn.transaction_no in existing_ids:
                continue

            review_txn = TransactionPendingReview(
                transaction_date=txn.transaction_date,
                transaction_no=txn.transaction_no,
                description=txn.description,
                debit=txn.debit,
                credit=txn.credit,
                currency=txn.currency,
                balance=txn.balance,
                counterparty=txn.counterparty,
                review_reason=f"报告生成异常，转入待核验: {error_msg}",
                review_category="report_generation_error",
                raw_data=txn.raw_data,
            )
            result.append(review_txn)

        return result

    def export_report_to_dict(self, report: ReconciliationReport) -> Dict[str, Any]:
        return report.model_dump(mode="json")

    def export_report_to_json(self, report: ReconciliationReport, indent: int = 2) -> str:
        return report.model_dump_json(indent=indent)

    def get_summary(self, report: ReconciliationReport) -> Dict[str, Any]:
        return {
            "report_id": report.report_id,
            "account_id": report.account_set.account_id,
            "account_name": report.account_set.account_name,
            "generated_at": report.generated_at,
            "total_transactions": report.total_transactions,
            "valid_transactions": report.valid_transactions,
            "filtered_out_foreign": report.filtered_out_transactions,
            "pending_review_count": report.pending_review_count,
            "opening_balance": report.opening_balance,
            "closing_balance": report.closing_balance_calculated,
            "total_diff": report.total_diff,
            "total_diff_percentage": report.total_diff_percentage,
            "has_discrepancy": abs(report.total_diff) > 0.01,
            "has_pending_review": report.pending_review_count > 0,
        }
