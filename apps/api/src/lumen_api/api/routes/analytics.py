from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from lumen_api.api.deps import get_analytics_service, get_current_user
from lumen_api.api.schemas import (
    AnalyticsSummaryResponse,
    CategoryBreakdownItemResponse,
    ErrorResponse,
    MonthlyTrendItemResponse,
)
from lumen_api.domain.entities import TransactionType, User
from lumen_api.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.get(
    "/summary",
    response_model=AnalyticsSummaryResponse,
    summary="Get income, expense, savings rate, and net worth summary",
    responses={401: {"model": ErrorResponse}},
)
async def get_summary(
    current_user: Annotated[User, Depends(get_current_user)],
    analytics_service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    start_date: Annotated[datetime | None, Query()] = None,
    end_date: Annotated[datetime | None, Query()] = None,
) -> AnalyticsSummaryResponse:
    summary = await analytics_service.get_summary(
        user_id=current_user.id,
        start_date=start_date,
        end_date=end_date,
    )
    return AnalyticsSummaryResponse.model_validate(summary)


@router.get(
    "/category-breakdown",
    response_model=list[CategoryBreakdownItemResponse],
    summary="Get spending or income breakdown by category",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def get_category_breakdown(
    current_user: Annotated[User, Depends(get_current_user)],
    analytics_service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    type: Annotated[TransactionType, Query()] = TransactionType.EXPENSE,
    start_date: Annotated[datetime | None, Query()] = None,
    end_date: Annotated[datetime | None, Query()] = None,
) -> list[CategoryBreakdownItemResponse]:
    items = await analytics_service.get_category_breakdown(
        user_id=current_user.id,
        txn_type=type,
        start_date=start_date,
        end_date=end_date,
    )
    return [CategoryBreakdownItemResponse.model_validate(item) for item in items]


@router.get(
    "/monthly-trend",
    response_model=list[MonthlyTrendItemResponse],
    summary="Get monthly income, expense, and net savings trend",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def get_monthly_trend(
    current_user: Annotated[User, Depends(get_current_user)],
    analytics_service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    months: Annotated[int, Query(ge=1, le=36)] = 6,
    start_date: Annotated[datetime | None, Query()] = None,
    end_date: Annotated[datetime | None, Query()] = None,
) -> list[MonthlyTrendItemResponse]:
    items = await analytics_service.get_monthly_trend(
        user_id=current_user.id,
        months=months,
        start_date=start_date,
        end_date=end_date,
    )
    return [MonthlyTrendItemResponse.model_validate(item) for item in items]
