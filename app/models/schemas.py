from datetime import datetime
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field


class TransactionRaw(BaseModel):
    transaction_date: Optional[datetime] = None
    transaction_no: Optional[str] = None
    description: Optional[str] = None
    debit: Optional[Union[float, str]] = 0.0
    credit: Optional[Union[float, str]] = 0.0
    currency: Optional[str] = None
    exchange_rate: Optional[Union[float, str]] = 1.0
    balance: Optional[Union[float, str]] = None
    counterparty: Optional[str] = None
    remark: Optional[str] = None
    raw_data: Dict[str, Any] = Field(default_factory=dict)


class TransactionCleaned(TransactionRaw):
    is_valid: bool = True
    invalid_reason: Optional[str] = None
    amount_cny: Optional[float] = 0.0
    needs_review: bool = False
    review_reason: Optional[str] = None
    review_category: Optional[str] = None


class TransactionPendingReview(BaseModel):
    transaction_date: Optional[datetime] = None
    transaction_no: Optional[str] = None
    description: Optional[str] = None
    debit: Optional[float] = None
    credit: Optional[float] = None
    currency: Optional[str] = None
    balance: Optional[float] = None
    counterparty: Optional[str] = None
    review_reason: str = ""
    review_category: str = "unrecognized_currency"
    raw_data: Dict[str, Any] = Field(default_factory=dict)


class AccountSet(BaseModel):
    account_id: str
    account_name: str
    bank_name: Optional[str] = None
    initial_balance: float = 0.0
    currency: str = "CNY"


class CalculationFormula(BaseModel):
    formula_id: str = "default"
    formula_name: str = "标准差额计算"
    expression: str = "debit - credit"
    description: Optional[str] = None


class CalculationRequest(BaseModel):
    account_set: AccountSet
    formula: Optional[CalculationFormula] = None
    adjustment_rules: Optional[Dict[str, float]] = None


class TransactionCalculated(TransactionCleaned):
    calculated_balance: float = 0.0
    diff_amount: float = 0.0
    diff_percentage: float = 0.0
    formula_used: str = ""


class ReconciliationReport(BaseModel):
    report_id: str
    account_set: AccountSet
    formula_used: CalculationFormula
    total_transactions: int
    valid_transactions: int
    invalid_transactions: int
    filtered_out_transactions: int
    pending_review_count: int
    opening_balance: float
    closing_balance_calculated: float
    closing_balance_statement: Optional[float]
    total_diff: float
    total_diff_percentage: float
    transactions: List[TransactionCalculated]
    pending_review_transactions: List[TransactionPendingReview]
    generated_at: datetime
    remarks: Optional[str] = None


class FileUploadResponse(BaseModel):
    file_id: str
    filename: str
    file_type: str
    total_records: int
    valid_cny_records: int
    invalid_records: int
    pending_review_count: int = 0


class RateCoefficient(BaseModel):
    coefficient_id: str = Field(default_factory=lambda: str(__import__('uuid').uuid4()))
    currency: str = "CNY"
    target_currency: str = "CNY"
    coefficient: float = 1.0
    effective_date: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class RateCoefficientTable(BaseModel):
    table_id: str = Field(default_factory=lambda: str(__import__('uuid').uuid4()))
    table_name: str
    coefficients: List[RateCoefficient] = []
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class AccountHierarchy(BaseModel):
    hierarchy_id: str = Field(default_factory=lambda: str(__import__('uuid').uuid4()))
    parent_account_id: str
    child_account_ids: List[str] = []
    coefficient_table_id: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class AccountSyncResult(BaseModel):
    account_id: str
    account_name: str
    old_coefficient: Optional[float] = None
    new_coefficient: Optional[float] = None
    old_closing_balance: Optional[float] = None
    new_closing_balance: Optional[float] = None
    diff_amount: Optional[float] = None
    recalculated: bool = True
    error: Optional[str] = None


class VerticalSyncRequest(BaseModel):
    hierarchy_id: str
    parent_coefficient_update: Optional[Dict[str, float]] = None
    trigger_recalculation: bool = True


class VerticalSyncResponse(BaseModel):
    sync_id: str
    hierarchy_id: str
    parent_account_id: str
    updated_child_accounts: List[AccountSyncResult]
    total_accounts_updated: int
    total_accounts_failed: int
    coefficient_table_id: Optional[str] = None
    synced_at: datetime = Field(default_factory=datetime.now)


class BatchRecalculationResult(BaseModel):
    batch_id: str
    total_accounts: int
    successful_recalculations: int
    failed_recalculations: int
    results: List[AccountSyncResult]
    completed_at: datetime = Field(default_factory=datetime.now)
