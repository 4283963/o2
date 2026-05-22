import pytest
from datetime import datetime
import pandas as pd
import io
import uuid

from app.models.schemas import (
    RateCoefficient,
    RateCoefficientTable,
    AccountHierarchy,
    VerticalSyncRequest,
    AccountSet,
    TransactionCleaned,
)
from app.modules.calculation.rate_coefficient_service import (
    RateCoefficientParser,
    HierarchyManager,
    VerticalSyncService,
)
from app.modules.calculation.balance_calculator import ReportGenerator


class TestRateCoefficient:
    def test_rate_coefficient_creation(self):
        coeff = RateCoefficient(
            currency="CNY",
            target_currency="USD",
            coefficient=0.14,
        )
        assert coeff.currency == "CNY"
        assert coeff.target_currency == "USD"
        assert coeff.coefficient == 0.14
        assert coeff.coefficient_id is not None

    def test_rate_coefficient_table_creation(self):
        coefficients = [
            RateCoefficient(currency="CNY", target_currency="USD", coefficient=0.14),
            RateCoefficient(currency="CNY", target_currency="EUR", coefficient=0.13),
        ]
        table = RateCoefficientTable(
            table_name="全球汇率系数表",
            coefficients=coefficients,
        )
        assert table.table_name == "全球汇率系数表"
        assert len(table.coefficients) == 2


class TestRateCoefficientParser:
    def test_parse_dict_table(self):
        data = {
            "coefficients": [
                {
                    "currency": "CNY",
                    "target_currency": "USD",
                    "coefficient": 0.14,
                },
                {
                    "currency": "CNY",
                    "target_currency": "EUR",
                    "coefficient": 0.13,
                },
            ]
        }
        parser = RateCoefficientParser()
        table = parser.parse_dict_table(data, "测试系数表")
        assert table.table_name == "测试系数表"
        assert len(table.coefficients) == 2
        assert table.coefficients[0].coefficient == 0.14

    def test_parse_excel_table(self):
        df = pd.DataFrame({
            "币种": ["CNY", "CNY"],
            "目标币种": ["USD", "EUR"],
            "平准系数": [0.14, 0.13],
        })
        buffer = io.BytesIO()
        df.to_excel(buffer, index=False, engine="openpyxl")
        buffer.seek(0)

        parser = RateCoefficientParser()
        table = parser.parse_excel_table(buffer.getvalue(), "汇率表.xlsx")
        assert len(table.coefficients) >= 1


class TestHierarchyManager:
    def setup_method(self):
        self.manager = HierarchyManager()

    def test_create_hierarchy(self):
        hierarchy = self.manager.create_hierarchy(
            parent_account_id="parent_001",
            child_account_ids=["child_001", "child_002"],
        )
        assert hierarchy.parent_account_id == "parent_001"
        assert len(hierarchy.child_account_ids) == 2
        assert hierarchy.hierarchy_id is not None

    def test_get_hierarchy(self):
        created = self.manager.create_hierarchy(
            parent_account_id="parent_001",
            child_account_ids=["child_001"],
        )
        retrieved = self.manager.get_hierarchy(created.hierarchy_id)
        assert retrieved is not None
        assert retrieved.hierarchy_id == created.hierarchy_id

    def test_update_hierarchy(self):
        created = self.manager.create_hierarchy(
            parent_account_id="parent_001",
            child_account_ids=["child_001"],
        )
        updated = self.manager.update_hierarchy(
            hierarchy_id=created.hierarchy_id,
            child_account_ids=["child_001", "child_002", "child_003"],
        )
        assert updated is not None
        assert len(updated.child_account_ids) == 3

    def test_delete_hierarchy(self):
        created = self.manager.create_hierarchy(
            parent_account_id="parent_001",
            child_account_ids=["child_001"],
        )
        assert self.manager.delete_hierarchy(created.hierarchy_id) is True
        assert self.manager.get_hierarchy(created.hierarchy_id) is None

    def test_add_coefficient_table(self):
        table = RateCoefficientTable(
            table_name="测试表",
            coefficients=[RateCoefficient(currency="CNY", target_currency="USD", coefficient=0.14)],
        )
        table_id = self.manager.add_coefficient_table(table)
        assert table_id is not None
        assert self.manager.get_coefficient_table(table_id) is not None

    def test_set_and_get_account_coefficient(self):
        self.manager.set_account_coefficient("acc_001", "CNY", 1.05)
        coeff = self.manager.get_account_coefficient("acc_001", "CNY")
        assert coeff == 1.05

    def test_get_account_coefficients(self):
        self.manager.set_account_coefficient("acc_001", "CNY", 1.05)
        self.manager.set_account_coefficient("acc_001", "USD", 0.98)
        coeffs = self.manager.get_account_coefficients("acc_001")
        assert len(coeffs) == 2
        assert coeffs["CNY"] == 1.05
        assert coeffs["USD"] == 0.98


class TestVerticalSyncService:
    def setup_method(self):
        self.hierarchy_manager = HierarchyManager()
        self.service = VerticalSyncService(self.hierarchy_manager)

    def test_get_coefficient_diff(self):
        hierarchy = self.hierarchy_manager.create_hierarchy(
            parent_account_id="parent_001",
            child_account_ids=["child_001", "child_002"],
        )

        self.hierarchy_manager.set_account_coefficient("parent_001", "CNY", 1.0)
        self.hierarchy_manager.set_account_coefficient("child_001", "CNY", 1.05)
        self.hierarchy_manager.set_account_coefficient("child_002", "CNY", 0.95)

        diff = self.service.get_coefficient_diff(hierarchy.hierarchy_id)
        assert "child_001" in diff
        assert "child_002" in diff
        assert abs(diff["child_001"]["CNY"] - 0.05) < 0.0001
        assert abs(diff["child_002"]["CNY"] - (-0.05)) < 0.0001


class TestReportGeneratorWithCoefficient:
    def setup_method(self):
        self.report_generator = ReportGenerator()
        self.account_set = AccountSet(
            account_id="test_acc",
            account_name="测试账套",
            initial_balance=1000.0,
        )
        self.transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=100.0,
                currency="CNY",
                is_valid=True,
            ),
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 2),
                debit=50.0,
                credit=0.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

    def test_generate_report_without_coefficient(self):
        report = self.report_generator.generate_report(
            transactions=self.transactions,
            account_set=self.account_set,
        )
        assert report.opening_balance == 1000.0
        assert report.closing_balance_calculated == 1050.0

    def test_generate_report_with_coefficient(self):
        report = self.report_generator.generate_report(
            transactions=self.transactions,
            account_set=self.account_set,
            coefficient=1.05,
        )
        assert report.opening_balance == 1000.0
        expected_first_diff = 100.0 * 1.05
        expected_second_diff = -50.0 * 1.05
        expected_closing = 1000.0 + expected_first_diff + expected_second_diff
        assert abs(report.closing_balance_calculated - expected_closing) < 0.01

    def test_coefficient_effect_matches_expected(self):
        report_normal = self.report_generator.generate_report(
            transactions=self.transactions,
            account_set=self.account_set,
        )

        report_adjusted = self.report_generator.generate_report(
            transactions=self.transactions,
            account_set=self.account_set,
            coefficient=2.0,
        )

        assert report_adjusted.closing_balance_calculated > report_normal.closing_balance_calculated


class TestFullVerticalSyncWorkflow:
    def setup_method(self):
        self.hierarchy_manager = HierarchyManager()
        self.vertical_sync_service = VerticalSyncService(self.hierarchy_manager)
        self.report_generator = ReportGenerator()

    def test_full_vertical_sync_workflow(self):
        parent_transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                is_valid=True,
            ),
        ]
        child1_transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=500.0,
                currency="CNY",
                is_valid=True,
            ),
        ]
        child2_transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=300.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        file_storage = {
            "parent_001": parent_transactions,
            "child_001": child1_transactions,
            "child_002": child2_transactions,
        }

        account_sets = {
            "parent_001": {
                "account_id": "parent_001",
                "account_name": "主账套",
                "initial_balance": 0.0,
            },
            "child_001": {
                "account_id": "child_001",
                "account_name": "子账套1",
                "initial_balance": 0.0,
            },
            "child_002": {
                "account_id": "child_002",
                "account_name": "子账套2",
                "initial_balance": 0.0,
            },
        }

        self.hierarchy_manager.set_account_coefficient("parent_001", "CNY", 1.0)

        table = RateCoefficientTable(
            table_name="子账套系数表",
            coefficients=[
                RateCoefficient(currency="CNY", target_currency="CNY", coefficient=1.05),
            ],
        )
        table_id = self.hierarchy_manager.add_coefficient_table(table)

        hierarchy = self.hierarchy_manager.create_hierarchy(
            parent_account_id="parent_001",
            child_account_ids=["child_001", "child_002"],
            coefficient_table_id=table_id,
        )

        self.hierarchy_manager.set_account_coefficient("parent_001", "CNY", 1.1)

        request = VerticalSyncRequest(
            hierarchy_id=hierarchy.hierarchy_id,
            parent_coefficient_update={"CNY": 1.1},
            trigger_recalculation=True,
        )

        result = self.vertical_sync_service.sync_hierarchy(
            request=request,
            account_sets=account_sets,
            file_storage=file_storage,
        )

        assert result.hierarchy_id == hierarchy.hierarchy_id
        assert result.parent_account_id == "parent_001"
        assert result.total_accounts_updated >= 0
        assert len(result.updated_child_accounts) == 2

    def test_batch_recalculation(self):
        parent_transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=1000.0,
                currency="CNY",
                is_valid=True,
            ),
        ]
        child_transactions = [
            TransactionCleaned(
                transaction_date=datetime(2026, 5, 1),
                debit=0.0,
                credit=500.0,
                currency="CNY",
                is_valid=True,
            ),
        ]

        file_storage = {
            "parent_001": parent_transactions,
            "child_001": child_transactions,
        }

        account_sets = {
            "parent_001": {
                "account_id": "parent_001",
                "account_name": "主账套",
                "initial_balance": 0.0,
            },
            "child_001": {
                "account_id": "child_001",
                "account_name": "子账套1",
                "initial_balance": 0.0,
            },
        }

        hierarchy = self.hierarchy_manager.create_hierarchy(
            parent_account_id="parent_001",
            child_account_ids=["child_001"],
        )

        result = self.vertical_sync_service.batch_recalculate(
            hierarchy_id=hierarchy.hierarchy_id,
            account_sets=account_sets,
            file_storage=file_storage,
        )

        assert result.total_accounts == 2
        assert result.successful_recalculations >= 0
