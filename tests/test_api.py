import os
import sys
import io
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi.testclient import TestClient
from app.main import app


class TestAPI:
    def setup_method(self):
        self.client = TestClient(app)

        sample_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "sample_data",
            "sample_statement.xlsx"
        )
        with open(sample_path, "rb") as f:
            self.sample_file_content = f.read()

    def test_health_check(self):
        response = self.client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"

    def test_root(self):
        response = self.client.get("/")
        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert "docs" in data

    def test_upload_excel_file(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        response = self.client.post("/api/v1/upload", files=files)
        assert response.status_code == 200
        data = response.json()
        assert "file_id" in data
        assert data["filename"] == "sample_statement.xlsx"
        assert data["file_type"] == "xlsx"
        assert data["total_records"] == 10
        assert data["valid_cny_records"] == 7
        assert data["invalid_records"] == 3

    def test_upload_unsupported_file(self):
        content = b"not a valid file"
        files = {"file": ("test.csv", content, "text/csv")}
        response = self.client.post("/api/v1/upload", files=files)
        assert response.status_code == 400
        assert "不支持的文件格式" in response.json()["detail"]

    def test_get_transactions(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        upload_response = self.client.post("/api/v1/upload", files=files)
        file_id = upload_response.json()["file_id"]

        response = self.client.get(f"/api/v1/files/{file_id}/transactions?valid_only=true")
        assert response.status_code == 200
        data = response.json()
        assert data["file_id"] == file_id
        assert data["total"] == 7
        assert len(data["transactions"]) == 7

    def test_get_transactions_invalid_only(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        upload_response = self.client.post("/api/v1/upload", files=files)
        file_id = upload_response.json()["file_id"]

        response = self.client.get(f"/api/v1/files/{file_id}/transactions?valid_only=false")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 10

    def test_get_transactions_not_found(self):
        response = self.client.get("/api/v1/files/nonexistent/transactions")
        assert response.status_code == 404

    def test_get_formulas(self):
        response = self.client.get("/api/v1/formulas")
        assert response.status_code == 200
        data = response.json()
        assert "formulas" in data
        assert len(data["formulas"]) >= 4
        formula_ids = [f["formula_id"] for f in data["formulas"]]
        assert "default" in formula_ids

    def test_validate_formula_valid(self):
        response = self.client.post(
            "/api/v1/formulas/validate",
            json={
                "formula_id": "test",
                "formula_name": "测试",
                "expression": "credit - debit",
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is True

    def test_validate_formula_invalid(self):
        response = self.client.post(
            "/api/v1/formulas/validate",
            json={
                "formula_id": "test",
                "formula_name": "测试",
                "expression": "__import__('os')",
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False

    def test_generate_reconciliation(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        upload_response = self.client.post("/api/v1/upload", files=files)
        file_id = upload_response.json()["file_id"]

        reconcile_data = {
            "account_set": {
                "account_id": "ACC001",
                "account_name": "测试账户",
                "bank_name": "测试银行",
                "initial_balance": 0.0,
                "currency": "CNY",
            },
            "formula": None,
            "adjustment_rules": None,
        }

        response = self.client.post(
            f"/api/v1/reconcile/{file_id}",
            json=reconcile_data,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["account_set"]["account_id"] == "ACC001"
        assert data["total_transactions"] == 10
        assert data["valid_transactions"] == 7
        assert data["filtered_out_transactions"] == 3
        assert data["opening_balance"] == 0.0
        assert len(data["transactions"]) == 7

    def test_generate_reconciliation_with_custom_formula(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        upload_response = self.client.post("/api/v1/upload", files=files)
        file_id = upload_response.json()["file_id"]

        reconcile_data = {
            "account_set": {
                "account_id": "ACC001",
                "account_name": "测试账户",
                "initial_balance": 0.0,
            },
            "formula": {
                "formula_id": "custom_fee",
                "formula_name": "自定义手续费",
                "expression": "credit - debit - 2",
                "description": "每笔扣2元",
            },
        }

        response = self.client.post(
            f"/api/v1/reconcile/{file_id}",
            json=reconcile_data,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["formula_used"]["formula_id"] == "custom_fee"
        assert data["valid_transactions"] == 7
        assert data["closing_balance_calculated"] < data["closing_balance_statement"]
        assert abs(data["total_diff"]) > 1000

    def test_generate_reconciliation_file_not_found(self):
        reconcile_data = {
            "account_set": {
                "account_id": "ACC001",
                "account_name": "测试账户",
                "initial_balance": 0.0,
            },
        }

        response = self.client.post(
            "/api/v1/reconcile/nonexistent",
            json=reconcile_data,
        )
        assert response.status_code == 404

    def test_get_report_summary(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        upload_response = self.client.post("/api/v1/upload", files=files)
        file_id = upload_response.json()["file_id"]

        response = self.client.get(
            f"/api/v1/reports/{file_id}/summary",
            params={
                "account_id": "ACC001",
                "account_name": "测试账户",
                "initial_balance": 1000.0,
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "ACC001"
        assert data["opening_balance"] == 1000.0
        assert data["valid_transactions"] == 7

    def test_get_currencies(self):
        response = self.client.get("/api/v1/currencies")
        assert response.status_code == 200
        data = response.json()
        assert "cny_variants" in data
        assert "known_foreign_currencies" in data
        assert "exotic_currencies" in data
        assert "currency_symbols" in data
        assert "CNY" in data["cny_variants"]
        assert "USD" in data["known_foreign_currencies"]
        assert "XBT" in data["exotic_currencies"]

    def test_delete_file(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        upload_response = self.client.post("/api/v1/upload", files=files)
        file_id = upload_response.json()["file_id"]

        delete_response = self.client.delete(f"/api/v1/files/{file_id}")
        assert delete_response.status_code == 200

        get_response = self.client.get(f"/api/v1/files/{file_id}/transactions")
        assert get_response.status_code == 404

    def test_delete_file_not_found(self):
        response = self.client.delete("/api/v1/files/nonexistent")
        assert response.status_code == 404

    def test_batch_reconcile(self):
        files = {
            "file": ("sample_statement.xlsx", self.sample_file_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        }
        upload1 = self.client.post("/api/v1/upload", files=files)
        upload2 = self.client.post("/api/v1/upload", files=files)
        file_id1 = upload1.json()["file_id"]
        file_id2 = upload2.json()["file_id"]

        response = self.client.post(
            "/api/v1/batch/reconcile",
            json={
                "file_ids": [file_id1, file_id2, "nonexistent"],
                "account_set": {
                    "account_id": "ACC001",
                    "account_name": "测试账户",
                    "initial_balance": 0.0,
                },
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert "batch_id" in data
        assert len(data["results"]) == 3
        assert data["results"][0]["file_id"] == file_id1
        assert "summary" in data["results"][0]
        assert data["results"][2]["error"] == "文件不存在"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
