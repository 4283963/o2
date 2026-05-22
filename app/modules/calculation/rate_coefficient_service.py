from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
import uuid
import pandas as pd
import io

from app.models.schemas import (
    RateCoefficient,
    RateCoefficientTable,
    AccountHierarchy,
    AccountSyncResult,
    VerticalSyncRequest,
    VerticalSyncResponse,
    BatchRecalculationResult,
)


class RateCoefficientParser:
    @staticmethod
    def parse_excel_table(file_content: bytes, filename: str) -> RateCoefficientTable:
        buffer = io.BytesIO(file_content)
        df = pd.read_excel(buffer, engine="openpyxl")

        table = RateCoefficientTable(
            table_name=filename.replace(".xlsx", "").replace(".xls", ""),
        )

        column_mapping = RateCoefficientParser._detect_columns(df.columns)

        for _, row in df.iterrows():
            try:
                coefficient = RateCoefficientParser._parse_row(row, column_mapping)
                if coefficient:
                    table.coefficients.append(coefficient)
            except Exception:
                continue

        return table

    @staticmethod
    def parse_dict_table(data: Dict[str, Any], table_name: str) -> RateCoefficientTable:
        table = RateCoefficientTable(table_name=table_name)

        coefficients_data = data.get("coefficients", [])
        for item in coefficients_data:
            try:
                coefficient = RateCoefficient(**item)
                table.coefficients.append(coefficient)
            except Exception:
                continue

        return table

    @staticmethod
    def _detect_columns(columns) -> Dict[str, str]:
        mapping = {}

        column_names = [str(col).strip().lower() for col in columns]

        for col in columns:
            col_lower = str(col).strip().lower()

            if any(kw in col_lower for kw in ["币种", "货币", "currency", "cur"]):
                if "target" not in col_lower and "目标" not in col_lower:
                    mapping["currency"] = str(col)

            if any(kw in col_lower for kw in ["目标币种", "target currency", "target"]):
                mapping["target_currency"] = str(col)

            if any(kw in col_lower for kw in ["系数", "平准系数", "coeff", "rate"]):
                mapping["coefficient"] = str(col)

            if any(kw in col_lower for kw in ["生效日期", "日期", "date", "effective"]):
                mapping["effective_date"] = str(col)

        return mapping

    @staticmethod
    def _parse_row(row: pd.Series, column_mapping: Dict[str, str]) -> Optional[RateCoefficient]:
        try:
            currency = str(row.get(column_mapping.get("currency", ""), "CNY")).strip()
            target_currency = str(row.get(column_mapping.get("target_currency", ""), "CNY")).strip()
            coefficient = float(row.get(column_mapping.get("coefficient", ""), 1.0))

            effective_date = None
            if "effective_date" in column_mapping:
                date_val = row.get(column_mapping["effective_date"])
                if pd.notna(date_val):
                    if isinstance(date_val, datetime):
                        effective_date = date_val
                    else:
                        effective_date = pd.to_datetime(date_val)

            return RateCoefficient(
                currency=currency,
                target_currency=target_currency,
                coefficient=coefficient,
                effective_date=effective_date,
            )
        except (ValueError, TypeError, KeyError):
            return None


class HierarchyManager:
    def __init__(self):
        self._hierarchies: Dict[str, AccountHierarchy] = {}
        self._coefficient_tables: Dict[str, RateCoefficientTable] = {}
        self._account_coefficients: Dict[str, Dict[str, float]] = {}

    def create_hierarchy(
        self,
        parent_account_id: str,
        child_account_ids: List[str],
        coefficient_table_id: Optional[str] = None,
    ) -> AccountHierarchy:
        hierarchy = AccountHierarchy(
            parent_account_id=parent_account_id,
            child_account_ids=child_account_ids,
            coefficient_table_id=coefficient_table_id,
        )
        self._hierarchies[hierarchy.hierarchy_id] = hierarchy
        return hierarchy

    def get_hierarchy(self, hierarchy_id: str) -> Optional[AccountHierarchy]:
        return self._hierarchies.get(hierarchy_id)

    def update_hierarchy(
        self,
        hierarchy_id: str,
        child_account_ids: Optional[List[str]] = None,
        coefficient_table_id: Optional[str] = None,
    ) -> Optional[AccountHierarchy]:
        hierarchy = self._hierarchies.get(hierarchy_id)
        if not hierarchy:
            return None

        if child_account_ids is not None:
            hierarchy.child_account_ids = child_account_ids

        if coefficient_table_id is not None:
            hierarchy.coefficient_table_id = coefficient_table_id

        hierarchy.updated_at = datetime.now()
        return hierarchy

    def delete_hierarchy(self, hierarchy_id: str) -> bool:
        if hierarchy_id in self._hierarchies:
            del self._hierarchies[hierarchy_id]
            return True
        return False

    def get_all_hierarchies(self) -> List[AccountHierarchy]:
        return list(self._hierarchies.values())

    def add_coefficient_table(self, table: RateCoefficientTable) -> str:
        self._coefficient_tables[table.table_id] = table
        return table.table_id

    def get_coefficient_table(self, table_id: str) -> Optional[RateCoefficientTable]:
        return self._coefficient_tables.get(table_id)

    def update_coefficient_table(
        self, table_id: str, coefficients: List[RateCoefficient]
    ) -> Optional[RateCoefficientTable]:
        table = self._coefficient_tables.get(table_id)
        if not table:
            return None

        table.coefficients = coefficients
        table.updated_at = datetime.now()
        return table

    def delete_coefficient_table(self, table_id: str) -> bool:
        if table_id in self._coefficient_tables:
            del self._coefficient_tables[table_id]
            return True
        return False

    def get_all_coefficient_tables(self) -> List[RateCoefficientTable]:
        return list(self._coefficient_tables.values())

    def set_account_coefficient(
        self, account_id: str, currency: str, coefficient: float
    ):
        if account_id not in self._account_coefficients:
            self._account_coefficients[account_id] = {}
        self._account_coefficients[account_id][currency] = coefficient

    def get_account_coefficient(
        self, account_id: str, currency: str
    ) -> float:
        return self._account_coefficients.get(account_id, {}).get(currency, 1.0)

    def get_account_coefficients(self, account_id: str) -> Dict[str, float]:
        return self._account_coefficients.get(account_id, {})


class VerticalSyncService:
    def __init__(self, hierarchy_manager: Optional[HierarchyManager] = None):
        self.hierarchy_manager = hierarchy_manager or HierarchyManager()
        self._report_generator = None

    def _get_report_generator(self):
        if self._report_generator is None:
            from app.modules.calculation.balance_calculator import ReportGenerator
            self._report_generator = ReportGenerator()
        return self._report_generator

    def sync_hierarchy(
        self,
        request: VerticalSyncRequest,
        account_sets: Dict[str, Any],
        file_storage: Dict[str, Any],
    ) -> VerticalSyncResponse:
        hierarchy = self.hierarchy_manager.get_hierarchy(request.hierarchy_id)
        if not hierarchy:
            raise ValueError(f"账套层级关系不存在: {request.hierarchy_id}")

        parent_account_id = hierarchy.parent_account_id
        child_account_ids = hierarchy.child_account_ids

        coefficient_table = None
        if hierarchy.coefficient_table_id:
            coefficient_table = self.hierarchy_manager.get_coefficient_table(
                hierarchy.coefficient_table_id
            )

        if request.parent_coefficient_update:
            for currency, new_coefficient in request.parent_coefficient_update.items():
                self.hierarchy_manager.set_account_coefficient(
                    parent_account_id, currency, new_coefficient
                )

        updated_results: List[AccountSyncResult] = []

        for child_id in child_account_ids:
            try:
                result = self._sync_child_account(
                    parent_account_id=parent_account_id,
                    child_account_id=child_id,
                    coefficient_table=coefficient_table,
                    account_sets=account_sets,
                    file_storage=file_storage,
                    trigger_recalculation=request.trigger_recalculation,
                )
                updated_results.append(result)
            except Exception as e:
                updated_results.append(
                    AccountSyncResult(
                        account_id=child_id,
                        account_name=child_id,
                        recalculated=False,
                        error=str(e),
                    )
                )

        successful = [r for r in updated_results if r.error is None]
        failed = [r for r in updated_results if r.error is not None]

        return VerticalSyncResponse(
            sync_id=str(uuid.uuid4()),
            hierarchy_id=request.hierarchy_id,
            parent_account_id=parent_account_id,
            updated_child_accounts=updated_results,
            total_accounts_updated=len(successful),
            total_accounts_failed=len(failed),
            coefficient_table_id=hierarchy.coefficient_table_id,
        )

    def _sync_child_account(
        self,
        parent_account_id: str,
        child_account_id: str,
        coefficient_table: Optional[RateCoefficientTable],
        account_sets: Dict[str, Any],
        file_storage: Dict[str, Any],
        trigger_recalculation: bool = True,
    ) -> AccountSyncResult:
        old_coefficients = self.hierarchy_manager.get_account_coefficients(child_account_id)

        new_coefficients = {}
        if coefficient_table:
            for coeff in coefficient_table.coefficients:
                parent_coeff = self.hierarchy_manager.get_account_coefficient(
                    parent_account_id, coeff.currency
                )
                new_coefficient = parent_coeff * coeff.coefficient
                new_coefficients[coeff.currency] = new_coefficient
                self.hierarchy_manager.set_account_coefficient(
                    child_account_id, coeff.currency, new_coefficient
                )

        result = AccountSyncResult(
            account_id=child_account_id,
            account_name=account_sets.get(child_account_id, {}).get("account_name", child_account_id) if isinstance(account_sets.get(child_account_id), dict) else child_account_id,
            old_coefficient=old_coefficients.get("CNY", 1.0),
            new_coefficient=new_coefficients.get("CNY", 1.0),
        )

        if trigger_recalculation and child_account_id in file_storage:
            try:
                from app.models.schemas import AccountSet

                account_set_data = account_sets.get(child_account_id)
                if account_set_data:
                    if isinstance(account_set_data, dict):
                        account_set = AccountSet(**account_set_data)
                    else:
                        account_set = account_set_data

                    transactions = file_storage[child_account_id]

                    child_coefficient = new_coefficients.get("CNY", 1.0) if new_coefficients else 1.0

                    report_generator = self._get_report_generator()
                    report = report_generator.generate_report(
                        transactions=transactions,
                        account_set=account_set,
                        coefficient=child_coefficient if child_coefficient != 1.0 else None,
                    )

                    result.old_closing_balance = account_sets.get(child_account_id, {}).get("last_closing_balance") if isinstance(account_sets.get(child_account_id), dict) else None
                    result.new_closing_balance = report.closing_balance_calculated
                    result.diff_amount = (
                        result.new_closing_balance - (result.old_closing_balance or 0)
                    )
            except Exception as e:
                result.recalculated = False
                result.error = f"重算失败: {str(e)}"

        return result

    def batch_recalculate(
        self,
        hierarchy_id: str,
        account_sets: Dict[str, Any],
        file_storage: Dict[str, Any],
    ) -> BatchRecalculationResult:
        hierarchy = self.hierarchy_manager.get_hierarchy(hierarchy_id)
        if not hierarchy:
            raise ValueError(f"账套层级关系不存在: {hierarchy_id}")

        results: List[AccountSyncResult] = []

        all_accounts = [hierarchy.parent_account_id] + hierarchy.child_account_ids

        for account_id in all_accounts:
            try:
                from app.models.schemas import AccountSet

                account_set_data = account_sets.get(account_id)
                if not account_set_data or account_id not in file_storage:
                    results.append(
                        AccountSyncResult(
                            account_id=account_id,
                            account_name=account_id,
                            recalculated=False,
                            error="缺少账套数据或文件数据",
                        )
                    )
                    continue

                if isinstance(account_set_data, dict):
                    account_set = AccountSet(**account_set_data)
                else:
                    account_set = account_set_data

                transactions = file_storage[account_id]

                report_generator = self._get_report_generator()
                report = report_generator.generate_report(
                    transactions=transactions,
                    account_set=account_set,
                )

                results.append(
                    AccountSyncResult(
                        account_id=account_id,
                        account_name=account_set.account_name,
                        new_closing_balance=report.closing_balance_calculated,
                        recalculated=True,
                    )
                )
            except Exception as e:
                results.append(
                    AccountSyncResult(
                        account_id=account_id,
                        account_name=account_id,
                        recalculated=False,
                        error=str(e),
                    )
                )

        successful = [r for r in results if r.recalculated]
        failed = [r for r in results if not r.recalculated]

        return BatchRecalculationResult(
            batch_id=str(uuid.uuid4()),
            total_accounts=len(all_accounts),
            successful_recalculations=len(successful),
            failed_recalculations=len(failed),
            results=results,
        )

    def get_coefficient_diff(
        self, hierarchy_id: str
    ) -> Dict[str, Dict[str, float]]:
        hierarchy = self.hierarchy_manager.get_hierarchy(hierarchy_id)
        if not hierarchy:
            return {}

        diff = {}

        parent_coeffs = self.hierarchy_manager.get_account_coefficients(
            hierarchy.parent_account_id
        )

        for child_id in hierarchy.child_account_ids:
            child_coeffs = self.hierarchy_manager.get_account_coefficients(child_id)
            child_diff = {}

            for currency, parent_value in parent_coeffs.items():
                child_value = child_coeffs.get(currency, 1.0)
                child_diff[currency] = child_value - parent_value

            diff[child_id] = child_diff

        return diff
