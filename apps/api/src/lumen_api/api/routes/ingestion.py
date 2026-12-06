import json
from email.parser import BytesParser
from email.policy import default as email_default_policy
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from lumen_api.api.deps import (
    get_csv_upload_store,
    get_current_user,
    get_ingestion_service,
)
from lumen_api.api.schemas import (
    CsvColumnMappingSchema,
    CsvConfirmRequest,
    CsvPreviewRequest,
    CsvPreviewResponse,
    CsvPreviewRowResponse,
    CsvUploadResponse,
    ErrorResponse,
    ImportBatchResponse,
    IngestionResultResponse,
    SmsIngestRequest,
)
from lumen_api.domain.entities import User
from lumen_api.domain.errors import ValidationError
from lumen_api.ingestion import (
    CsvColumnMapping,
    CsvStatementSource,
    SmsAlertParser,
    inspect_csv,
)
from lumen_api.services.ingestion_service import (
    IngestionService,
    InMemoryCsvUploadStore,
)

router = APIRouter(prefix="/api/v1/ingestion", tags=["ingestion"])


def _to_domain_mapping(schema: CsvColumnMappingSchema) -> CsvColumnMapping:
    return CsvColumnMapping(
        date_column=schema.date_column,
        description_column=schema.description_column,
        amount_column=schema.amount_column,
        debit_column=schema.debit_column,
        credit_column=schema.credit_column,
        type_column=schema.type_column,
        merchant_column=schema.merchant_column,
        reference_column=schema.reference_column,
    )


def _to_schema_mapping(mapping: CsvColumnMapping) -> CsvColumnMappingSchema:
    return CsvColumnMappingSchema(
        date_column=mapping.date_column,
        description_column=mapping.description_column,
        amount_column=mapping.amount_column,
        debit_column=mapping.debit_column,
        credit_column=mapping.credit_column,
        type_column=mapping.type_column,
        merchant_column=mapping.merchant_column,
        reference_column=mapping.reference_column,
    )


async def _extract_csv_payload(request: Request) -> tuple[str | None, str]:
    content_type = request.headers.get("content-type", "")
    body = await request.body()
    if not body:
        raise ValidationError(
            code="CSV_EMPTY_OR_INVALID",
            message="CSV payload is empty.",
        )

    if "application/json" in content_type:
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception as exc:
            raise ValidationError(
                code="CSV_INVALID_JSON",
                message="Invalid JSON payload for CSV upload.",
            ) from exc
        csv_content = data.get("csv_content")
        if not isinstance(csv_content, str) or not csv_content.strip():
            raise ValidationError(
                code="CSV_EMPTY_OR_INVALID",
                message="csv_content must be a non-empty string.",
            )
        filename = data.get("filename")
        return (str(filename) if filename else None), csv_content

    if "multipart/form-data" in content_type:
        header_bytes = (
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii")
        )
        raw_msg = header_bytes + body
        msg = BytesParser(policy=email_default_policy).parsebytes(raw_msg)
        if msg.is_multipart():
            for part in msg.iter_parts():
                if part.get_param("name", header="content-disposition") in (
                    "file",
                    "csv",
                ):
                    filename = part.get_filename()
                    payload = part.get_payload(decode=True)
                    if isinstance(payload, (bytes, bytearray)):
                        return filename, bytes(payload).decode(
                            "utf-8", errors="replace"
                        )
        raise ValidationError(
            code="CSV_EMPTY_OR_INVALID",
            message="Multipart upload must include a 'file' field.",
        )

    return None, body.decode("utf-8", errors="replace")


def _resolve_csv_content(
    *,
    user_id: UUID,
    upload_id: UUID | None,
    csv_content: str | None,
    filename: str | None,
    store: InMemoryCsvUploadStore,
) -> tuple[str, str | None]:
    if upload_id is not None:
        staged = store.get_for_user(user_id=user_id, upload_id=upload_id)
        return staged.content, filename or staged.filename
    if csv_content is not None and csv_content.strip():
        return csv_content, filename
    raise ValidationError(
        code="CSV_SOURCE_REQUIRED",
        message="Either upload_id or csv_content must be provided.",
    )


@router.post(
    "/csv/upload",
    response_model=CsvUploadResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload a CSV statement and auto-detect delimiter, date format, and columns",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def upload_csv(
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    upload_store: Annotated[InMemoryCsvUploadStore, Depends(get_csv_upload_store)],
) -> CsvUploadResponse:
    filename, content = await _extract_csv_payload(request)
    detection = inspect_csv(content)
    staged = upload_store.save(
        user_id=current_user.id,
        filename=filename,
        content=content,
    )
    return CsvUploadResponse(
        upload_id=staged.upload_id,
        filename=staged.filename,
        detected_delimiter=detection.delimiter,
        detected_date_format=detection.date_format,
        headers=detection.headers,
        suggested_mapping=_to_schema_mapping(detection.suggested_mapping),
        total_rows=detection.total_rows,
    )


@router.post(
    "/csv/preview",
    response_model=CsvPreviewResponse,
    summary="Preview the first 20 normalised CSV rows with duplicate flags",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def preview_csv(
    payload: CsvPreviewRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
    upload_store: Annotated[InMemoryCsvUploadStore, Depends(get_csv_upload_store)],
) -> CsvPreviewResponse:
    content, _ = _resolve_csv_content(
        user_id=current_user.id,
        upload_id=payload.upload_id,
        csv_content=payload.csv_content,
        filename=None,
        store=upload_store,
    )
    source = CsvStatementSource(
        content=content,
        mapping=_to_domain_mapping(payload.mapping),
        delimiter=payload.delimiter,
        date_format=payload.date_format,
    )
    rows, total_rows = await ingestion_service.preview(
        user_id=current_user.id,
        source=source,
        wallet_id=payload.wallet_id,
        limit=20,
    )
    preview_rows = [
        CsvPreviewRowResponse(
            occurred_at=r.occurred_at,
            amount_minor=r.amount_minor,
            type=r.type,
            merchant_raw=r.merchant_raw,
            merchant_norm=r.merchant_norm,
            description=r.description,
            row_hash=r.row_hash,
            is_duplicate=r.is_duplicate,
        )
        for r in rows
    ]
    return CsvPreviewResponse(
        rows=preview_rows,
        total_rows=total_rows,
        duplicate_count=sum(1 for r in preview_rows if r.is_duplicate),
    )


@router.post(
    "/csv/confirm",
    response_model=IngestionResultResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Confirm column mapping and import CSV transactions idempotently",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def confirm_csv_import(
    payload: CsvConfirmRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
    upload_store: Annotated[InMemoryCsvUploadStore, Depends(get_csv_upload_store)],
) -> IngestionResultResponse:
    content, filename = _resolve_csv_content(
        user_id=current_user.id,
        upload_id=payload.upload_id,
        csv_content=payload.csv_content,
        filename=payload.filename,
        store=upload_store,
    )
    source = CsvStatementSource(
        content=content,
        mapping=_to_domain_mapping(payload.mapping),
        delimiter=payload.delimiter,
        date_format=payload.date_format,
    )
    result = await ingestion_service.ingest(
        user_id=current_user.id,
        source=source,
        default_wallet_id=payload.wallet_id,
        filename=filename,
    )
    return IngestionResultResponse(
        batch=ImportBatchResponse.model_validate(result.batch),
        total_rows=result.total_rows,
        imported_rows=result.imported_rows,
        duplicates_skipped=result.duplicates_skipped,
        message=f"duplicates skipped: {result.duplicates_skipped}",
    )


@router.post(
    "/sms",
    response_model=IngestionResultResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Parse a pasted UPI/bank SMS alert and ingest it as a transaction",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def ingest_sms_alert(
    payload: SmsIngestRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> IngestionResultResponse:
    parser = SmsAlertParser()
    source = parser.to_source(payload.text)
    result = await ingestion_service.ingest(
        user_id=current_user.id,
        source=source,
        default_wallet_id=payload.wallet_id,
        filename="sms-alert",
    )
    return IngestionResultResponse(
        batch=ImportBatchResponse.model_validate(result.batch),
        total_rows=result.total_rows,
        imported_rows=result.imported_rows,
        duplicates_skipped=result.duplicates_skipped,
        message=f"duplicates skipped: {result.duplicates_skipped}",
    )
