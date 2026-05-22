import io
import json
import uuid
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, UploadFile, File, HTTPException, Body, Query
from fastapi.responses import JSONResponse, StreamingResponse

from app.models.schemas import (
    CalculationRequest,
    CalculationFormula,
    ReconciliationReport,
    FileUploadResponse,
    TransactionCleaned,
    RateCoefficientTable,
    AccountHierarchy,
    VerticalSyncRequest,
    VerticalSyncResponse,
)
from app.modules.cleaning.cleaner import DataCleaner
from app.modules.calculation.balance_calculator import ReportGenerator
from app.modules.calculation.formula_engine import FormulaEngine
from app.modules.calculation.rate_coefficient_service import (
    RateCoefficientParser,
    HierarchyManager,
    VerticalSyncService,
)

router = APIRouter(prefix="/api/v1", tags=["银行流水"])

data_cleaner = DataCleaner()
report_generator = ReportGenerator()
formula_engine = FormulaEngine()
rate_coefficient_parser = RateCoefficientParser()
hierarchy_manager = HierarchyManager()
vertical_sync_service = VerticalSyncService(hierarchy_manager)

file_storage: Dict[str, List[TransactionCleaned]] = {}
account_set_storage: Dict[str, Any] = {}


@router.post("/upload", response_model=FileUploadResponse, summary="上传银行流水文件")
async def upload_statement(
    file: UploadFile = File(..., description="PDF或Excel格式的银行流水文件"),
    encoding: Optional[str] = Query(None, description="文件编码"),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    if not file.filename.lower().endswith((".pdf", ".xlsx", ".xls")):
        raise HTTPException(
            status_code=400,
            detail="不支持的文件格式，请上传PDF或Excel文件",
        )

    try:
        content = await file.read()

        cleaned_transactions, stats = data_cleaner.process_file(content, file.filename)

        file_id = str(uuid.uuid4())
        file_storage[file_id] = cleaned_transactions

        file_type = file.filename.split(".")[-1].lower()

        return FileUploadResponse(
            file_id=file_id,
            filename=file.filename,
            file_type=file_type,
            total_records=stats["total_raw"],
            valid_cny_records=stats["cny_valid_count"],
            invalid_records=stats["invalid_count"],
            pending_review_count=stats.get("pending_review_count", 0),
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"文件处理失败: {str(e)}")


@router.get("/files/{file_id}/pending-review", summary="获取待核验账目列表")
async def get_pending_review(
    file_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
):
    if file_id not in file_storage:
        raise HTTPException(status_code=404, detail="文件不存在或已过期")

    transactions = file_storage[file_id]
    pending_review = data_cleaner.get_pending_review_transactions(transactions)

    paginated = pending_review[skip : skip + limit]

    return JSONResponse(
        content={
            "file_id": file_id,
            "total_pending": len(pending_review),
            "skip": skip,
            "limit": limit,
            "pending_review_transactions": [t.model_dump(mode="json") for t in paginated],
        }
    )


@router.get("/files/{file_id}/transactions", summary="获取已上传文件的交易明细")
async def get_transactions(
    file_id: str,
    valid_only: bool = Query(True, description="仅返回有效的人民币交易"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
):
    if file_id not in file_storage:
        raise HTTPException(status_code=404, detail="文件不存在或已过期")

    transactions = file_storage[file_id]

    if valid_only:
        transactions = data_cleaner.filter_cny_only(transactions)

    paginated = transactions[skip : skip + limit]

    return JSONResponse(
        content={
            "file_id": file_id,
            "total": len(transactions),
            "skip": skip,
            "limit": limit,
            "transactions": [t.model_dump(mode="json") for t in paginated],
        }
    )


@router.get("/formulas", summary="获取可用的计算公式列表")
async def get_formulas():
    formulas = formula_engine.get_available_formulas()
    return {"formulas": [f.model_dump() for f in formulas]}


@router.post("/formulas/validate", summary="验证自定义计算公式")
async def validate_formula(formula: CalculationFormula):
    is_valid = formula_engine.validate_formula(formula)
    return {
        "valid": is_valid,
        "formula_id": formula.formula_id,
        "expression": formula.expression,
        "message": "公式有效" if is_valid else "公式包含非法字符或函数",
    }


@router.post("/reconcile/{file_id}", response_model=ReconciliationReport, summary="生成对账报告")
async def generate_reconciliation(
    file_id: str,
    request: CalculationRequest,
):
    if file_id not in file_storage:
        raise HTTPException(status_code=404, detail="文件不存在或已过期")

    transactions = file_storage[file_id]

    try:
        report = report_generator.generate_report(
            transactions=transactions,
            account_set=request.account_set,
            formula=request.formula,
            adjustment_rules=request.adjustment_rules,
        )

        return report

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"对账计算失败: {str(e)}")


@router.get("/reports/{report_id}/download", summary="下载对账报告JSON")
async def download_report(
    file_id: str = Query(..., description="文件ID"),
    account_id: str = Query(..., description="账套ID"),
    account_name: str = Query(..., description="账套名称"),
    initial_balance: float = Query(0.0, description="期初余额"),
    formula_expression: Optional[str] = Query(None, description="自定义公式"),
    formula_name: Optional[str] = Query(None, description="公式名称"),
):
    if file_id not in file_storage:
        raise HTTPException(status_code=404, detail="文件不存在或已过期")

    from app.models.schemas import AccountSet, CalculationFormula

    transactions = file_storage[file_id]
    account_set = AccountSet(
        account_id=account_id,
        account_name=account_name,
        initial_balance=initial_balance,
    )

    formula = None
    if formula_expression:
        formula = CalculationFormula(
            formula_id="custom",
            formula_name=formula_name or "自定义公式",
            expression=formula_expression,
        )

    try:
        report = report_generator.generate_report(
            transactions=transactions,
            account_set=account_set,
            formula=formula,
        )

        json_content = report_generator.export_report_to_json(report, indent=2)

        filename = f"reconciliation_report_{report.report_id}.json"

        return StreamingResponse(
            io.BytesIO(json_content.encode("utf-8")),
            media_type="application/json",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
            },
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/reports/{file_id}/summary", summary="获取对账报告摘要")
async def get_report_summary(
    file_id: str,
    account_id: str = Query(..., description="账套ID"),
    account_name: str = Query(..., description="账套名称"),
    initial_balance: float = Query(0.0, description="期初余额"),
):
    if file_id not in file_storage:
        raise HTTPException(status_code=404, detail="文件不存在或已过期")

    from app.models.schemas import AccountSet

    transactions = file_storage[file_id]
    account_set = AccountSet(
        account_id=account_id,
        account_name=account_name,
        initial_balance=initial_balance,
    )

    try:
        report = report_generator.generate_report(
            transactions=transactions,
            account_set=account_set,
        )

        summary = report_generator.get_summary(report)

        return {"report_id": report.report_id, **summary}

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/batch/reconcile", summary="批量处理多账套对账")
async def batch_reconcile(
    file_ids: List[str] = Body(..., embed=True, description="文件ID列表"),
    account_set: Any = Body(...),
    formula: Optional[CalculationFormula] = Body(None),
):
    from app.models.schemas import AccountSet

    account_set_obj = AccountSet(**account_set) if isinstance(account_set, dict) else account_set

    results = []
    for file_id in file_ids:
        if file_id not in file_storage:
            results.append({"file_id": file_id, "error": "文件不存在"})
            continue

        try:
            transactions = file_storage[file_id]
            report = report_generator.generate_report(
                transactions=transactions,
                account_set=account_set_obj,
                formula=formula,
            )
            results.append(
                {
                    "file_id": file_id,
                    "report_id": report.report_id,
                    "summary": report_generator.get_summary(report),
                }
            )
        except Exception as e:
            results.append({"file_id": file_id, "error": str(e)})

    return {"batch_id": str(uuid.uuid4()), "results": results}


@router.delete("/files/{file_id}", summary="删除已上传的文件数据")
async def delete_file(file_id: str):
    if file_id in file_storage:
        del file_storage[file_id]
        return {"message": "文件数据已删除", "file_id": file_id}
    raise HTTPException(status_code=404, detail="文件不存在")


@router.get("/currencies", summary="获取支持的币种信息")
async def get_currencies():
    from app.modules.cleaning.currency_filter import CurrencyFilter

    cf = CurrencyFilter()
    return {
        "cny_variants": list(cf.CNY_VARIANTS),
        "known_foreign_currencies": list(cf.KNOWN_FOREIGN_CURRENCIES),
        "exotic_currencies": list(cf.EXOTIC_CURRENCY_PATTERNS),
        "currency_symbols": cf.CURRENCY_SYMBOLS,
        "allowed_currencies": cf.allowed,
    }


@router.post("/coefficient-tables/upload", summary="上传汇率平准系数表")
async def upload_coefficient_table(
    file: UploadFile = File(..., description="Excel格式的汇率平准系数表"),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    if not file.filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(
            status_code=400,
            detail="不支持的文件格式，请上传Excel文件",
        )

    try:
        content = await file.read()
        table = rate_coefficient_parser.parse_excel_table(content, file.filename)
        table_id = hierarchy_manager.add_coefficient_table(table)

        return {
            "table_id": table_id,
            "table_name": table.table_name,
            "coefficient_count": len(table.coefficients),
            "created_at": table.created_at,
        }

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"系数表解析失败: {str(e)}")


@router.post("/coefficient-tables", summary="创建汇率平准系数表")
async def create_coefficient_table(table: RateCoefficientTable):
    try:
        table_id = hierarchy_manager.add_coefficient_table(table)
        return {"table_id": table_id, "table_name": table.table_name}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建系数表失败: {str(e)}")


@router.get("/coefficient-tables", summary="获取所有汇率平准系数表")
async def get_coefficient_tables():
    tables = hierarchy_manager.get_all_coefficient_tables()
    return {
        "total": len(tables),
        "tables": [
            {
                "table_id": t.table_id,
                "table_name": t.table_name,
                "coefficient_count": len(t.coefficients),
                "created_at": t.created_at,
            }
            for t in tables
        ],
    }


@router.get("/coefficient-tables/{table_id}", summary="获取汇率平准系数表详情")
async def get_coefficient_table(table_id: str):
    table = hierarchy_manager.get_coefficient_table(table_id)
    if not table:
        raise HTTPException(status_code=404, detail="系数表不存在")
    return table


@router.delete("/coefficient-tables/{table_id}", summary="删除汇率平准系数表")
async def delete_coefficient_table(table_id: str):
    if hierarchy_manager.delete_coefficient_table(table_id):
        return {"message": "系数表已删除", "table_id": table_id}
    raise HTTPException(status_code=404, detail="系数表不存在")


@router.post("/hierarchies", summary="创建账套层级关系")
async def create_hierarchy(hierarchy: AccountHierarchy):
    try:
        created = hierarchy_manager.create_hierarchy(
            parent_account_id=hierarchy.parent_account_id,
            child_account_ids=hierarchy.child_account_ids,
            coefficient_table_id=hierarchy.coefficient_table_id,
        )
        return created
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建层级关系失败: {str(e)}")


@router.get("/hierarchies", summary="获取所有账套层级关系")
async def get_hierarchies():
    hierarchies = hierarchy_manager.get_all_hierarchies()
    return {"total": len(hierarchies), "hierarchies": hierarchies}


@router.get("/hierarchies/{hierarchy_id}", summary="获取账套层级关系详情")
async def get_hierarchy(hierarchy_id: str):
    hierarchy = hierarchy_manager.get_hierarchy(hierarchy_id)
    if not hierarchy:
        raise HTTPException(status_code=404, detail="层级关系不存在")

    diff = vertical_sync_service.get_coefficient_diff(hierarchy_id)

    return {
        "hierarchy": hierarchy,
        "coefficient_diff": diff,
    }


@router.put("/hierarchies/{hierarchy_id}", summary="更新账套层级关系")
async def update_hierarchy(
    hierarchy_id: str,
    child_account_ids: Optional[List[str]] = Body(None),
    coefficient_table_id: Optional[str] = Body(None),
):
    updated = hierarchy_manager.update_hierarchy(
        hierarchy_id=hierarchy_id,
        child_account_ids=child_account_ids,
        coefficient_table_id=coefficient_table_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="层级关系不存在")
    return updated


@router.delete("/hierarchies/{hierarchy_id}", summary="删除账套层级关系")
async def delete_hierarchy(hierarchy_id: str):
    if hierarchy_manager.delete_hierarchy(hierarchy_id):
        return {"message": "层级关系已删除", "hierarchy_id": hierarchy_id}
    raise HTTPException(status_code=404, detail="层级关系不存在")


@router.post("/hierarchies/{hierarchy_id}/accounts/{account_id}/coefficients", summary="设置账套汇率平准系数")
async def set_account_coefficient(
    hierarchy_id: str,
    account_id: str,
    currency: str = Body(...),
    coefficient: float = Body(...),
):
    hierarchy = hierarchy_manager.get_hierarchy(hierarchy_id)
    if not hierarchy:
        raise HTTPException(status_code=404, detail="层级关系不存在")

    hierarchy_manager.set_account_coefficient(account_id, currency, coefficient)
    return {
        "hierarchy_id": hierarchy_id,
        "account_id": account_id,
        "currency": currency,
        "coefficient": coefficient,
    }


@router.post("/vertical-sync", response_model=VerticalSyncResponse, summary="触发垂直联动同步")
async def trigger_vertical_sync(request: VerticalSyncRequest):
    try:
        result = vertical_sync_service.sync_hierarchy(
            request=request,
            account_sets=account_set_storage,
            file_storage=file_storage,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"垂直同步失败: {str(e)}")


@router.post("/hierarchies/{hierarchy_id}/batch-recalculate", summary="批量重算账套层级下的所有账套")
async def batch_recalculate_hierarchy(hierarchy_id: str):
    try:
        result = vertical_sync_service.batch_recalculate(
            hierarchy_id=hierarchy_id,
            account_sets=account_set_storage,
            file_storage=file_storage,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"批量重算失败: {str(e)}")


@router.post("/account-sets/{account_id}", summary="绑定账套与文件")
async def bind_account_to_file(
    account_id: str,
    file_id: str = Body(...),
    account_name: str = Body(...),
    initial_balance: float = Body(0.0),
    currency: str = Body("CNY"),
):
    if file_id not in file_storage:
        raise HTTPException(status_code=404, detail="文件不存在")

    from app.models.schemas import AccountSet

    account_set = AccountSet(
        account_id=account_id,
        account_name=account_name,
        initial_balance=initial_balance,
        currency=currency,
    )

    account_set_storage[account_id] = account_set
    file_storage[account_id] = file_storage[file_id]

    return {
        "account_id": account_id,
        "account_name": account_name,
        "file_id": file_id,
        "transaction_count": len(file_storage[file_id]),
    }
