"""Shared export/compliance contracts for Week 1–2 architecture alignment."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ExportStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    VALIDATING = "validating"
    REQUIRES_REVIEW = "requires_review"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ValidationSeverity(str, Enum):
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class ValidationCategory(str, Enum):
    GEOMETRY = "geometry"
    DIMENSION = "dimension"
    ZONING = "zoning"
    OCCUPANCY = "occupancy"
    STRUCTURE = "structure"
    EXPORT_INTEGRITY = "export_integrity"


class ExportFormat(str, Enum):
    DXF = "dxf"
    IFC = "ifc"
    DWG = "dwg"
    PDF = "pdf"
    REVIT_PACKAGE = "revit_package"
    CSV = "csv"
    JSON = "json"
    ZIP = "zip"


class ApprovalState(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class JurisdictionSummary(BaseModel):
    jurisdiction_id: str
    label: str
    schema_version: int = 1
    status: str = Field(default="active", description="Lifecycle status for availability.")
    supported_exports: list[ExportFormat] = Field(
        default_factory=lambda: [ExportFormat.DXF, ExportFormat.IFC, ExportFormat.DWG]
    )


class CompliancePresetSummary(BaseModel):
    preset_id: str
    jurisdiction_id: str
    label: str
    description: str
    default_approval_state: ApprovalState = ApprovalState.PENDING_REVIEW
    rule_version: str


class JurisdictionContractsResponse(BaseModel):
    jurisdictions: list[JurisdictionSummary] = Field(default_factory=list)


class CompliancePresetsResponse(BaseModel):
    presets: list[CompliancePresetSummary] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    category: ValidationCategory
    severity: ValidationSeverity
    code: str = Field(..., description="Stable issue code for frontend grouping and filtering.")
    message: str
    element_ref: str | None = Field(
        default=None,
        description="Optional pointer to room/door/window/object key in export model.",
    )
    suggested_fix: str | None = None
    jurisdiction: str | None = None
    rule_version: str | None = None
    review_state: ApprovalState | None = Field(
        default=None,
        description="Optional review workflow state (pending_review/approved/rejected).",
    )


class ExportValidationPayload(BaseModel):
    export_id: str | None = None
    status: ExportStatus
    format: ExportFormat
    issues: list[ValidationIssue] = Field(default_factory=list)


class ExportLifecycleContract(BaseModel):
    states: list[ExportStatus] = Field(
        default_factory=lambda: [
            ExportStatus.QUEUED,
            ExportStatus.PROCESSING,
            ExportStatus.VALIDATING,
            ExportStatus.REQUIRES_REVIEW,
            ExportStatus.COMPLETED,
            ExportStatus.FAILED,
            ExportStatus.CANCELLED,
        ]
    )
    terminal_states: list[ExportStatus] = Field(
        default_factory=lambda: [
            ExportStatus.COMPLETED,
            ExportStatus.FAILED,
            ExportStatus.CANCELLED,
        ]
    )
    retryable_states: list[ExportStatus] = Field(
        default_factory=lambda: [
            ExportStatus.FAILED,
            ExportStatus.CANCELLED,
        ]
    )


# ── Week 2: persistence + frontend progress contract (Yehor / Sunny) ──────────


class ExportCreate(BaseModel):
    """Request body for POST /api/v1/exports (Yehor persistence layer)."""

    project_id: str
    format: ExportFormat
    source_job_id: str | None = None
    idempotency_key: str = Field(..., min_length=8, max_length=128)
    compliance_preset_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExportResponse(BaseModel):
    """
    Canonical export row for list/detail APIs and Sunny PR #55 export history UI.
    `file_path` is denormalized from linked files.path for display/download wiring.
    """

    id: str
    project_id: str
    format: ExportFormat
    status: ExportStatus
    progress_percent: int = Field(default=0, ge=0, le=100)
    retry_count: int = Field(default=0, ge=0)
    artifact_file_id: str | None = None
    compliance_record_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    file_path: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExportListResponse(BaseModel):
    exports: list[ExportResponse] = Field(default_factory=list)
    total: int = 0


class ExportProgressFieldSpec(BaseModel):
    """Documents one field in ExportResponse for frontend contract sync."""

    name: str
    type: str
    required: bool
    description: str


class ExportProgressContract(BaseModel):
    """
    Frontend export progress/error contract (Sunny week2 step4+).
    Mirrors export_contracts enums — no page-specific payload variants.
    """

    response_fields: list[ExportProgressFieldSpec]
    status_labels: dict[str, str]
    in_progress_states: list[ExportStatus]
    retryable_states: list[ExportStatus]
    terminal_states: list[ExportStatus]
    download_via: str = Field(
        default="artifact_file_id",
        description="Use files signed-url endpoint with this id when status=completed.",
    )
    retry_endpoint: str = Field(default="POST /api/v1/exports/{export_id}/retry")
    validation_endpoint: str = Field(default="GET /api/v1/exports/{export_id}/validation")


# ── Week 2: pipeline stage gates (Tazwar worker) ────────────────────────────


class PipelineStage(str, Enum):
    VALIDATION_PRECHECK = "validation_precheck"
    PREPROCESSING = "preprocessing"
    GEOMETRY_TRANSFORMATION = "geometry_transformation"
    METADATA_INJECTION = "metadata_injection"
    EXPORT_GENERATION = "export_generation"
    INTEGRITY_VERIFICATION = "integrity_verification"
    ARTIFACT_STORAGE = "artifact_storage"


class StageGateRule(BaseModel):
    stage: PipelineStage
    entry_status: ExportStatus
    exit_status: ExportStatus
    on_failure_status: ExportStatus = ExportStatus.FAILED
    requires_preflight: bool = False
    requires_postflight: bool = False
    description: str


class ExportStageCatalog(BaseModel):
    """Entry/exit rules for export pipeline stages — worker must not skip gates."""

    stages: list[StageGateRule]
    max_retries_default: int = 3
    requires_idempotency_key: bool = True


# ── Week 2: validation preflight / postflight framework ─────────────────────


class PreflightReport(BaseModel):
    export_id: str | None = None
    can_proceed: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    checked_at_stage: PipelineStage = PipelineStage.VALIDATION_PRECHECK


class PostflightReport(BaseModel):
    export_id: str | None = None
    passed: bool
    requires_review: bool = False
    issues: list[ValidationIssue] = Field(default_factory=list)
    checked_at_stage: PipelineStage = PipelineStage.INTEGRITY_VERIFICATION


# ── Week 2: Revit-compatible package mapping (Phase 1 — no native .rvt) ─────


class RevitElementMapping(BaseModel):
    krafzen_type: str
    revit_category: str
    revit_family_hint: str | None = None
    parameter_map: dict[str, str] = Field(default_factory=dict)


class RevitPackageManifest(BaseModel):
    """
    Metadata bundle for revit_package format.
    Plugin Phase 2 consumes this JSON; MVP stores it alongside DXF/IFC/DWG artifacts.
    """

    package_version: str = "1.0"
    source_export_id: str
    project_id: str
    levels: list[str] = Field(default_factory=list)
    element_mappings: list[RevitElementMapping] = Field(default_factory=list)
    geometry_ref: str | None = Field(
        default=None,
        description="Pointer to canonical ExportModel JSON or artifact file id.",
    )
    compliance_record_id: str | None = None


class RevitCompatibilitySpec(BaseModel):
    phase: str = Field(default="1", description="1 = metadata package only; 2 = native add-in")
    native_rvt_generation: bool = False
    supported_revit_versions: list[str] = Field(
        default_factory=lambda: ["2022", "2023", "2024", "2025"]
    )
    package_format: str = "revit_package"
    element_mappings: list[RevitElementMapping] = Field(default_factory=list)
    example_manifest: dict[str, Any] = Field(
        default_factory=dict,
        description="Sample revit_package JSON bundle shape for Yehor/Tazwar artifact metadata.",
    )

