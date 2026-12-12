from typing import Annotated

from fastapi import APIRouter, Depends

from lumen_api.api.deps import get_demo_service, require_admin
from lumen_api.api.schemas import DemoResetResponse, ErrorResponse
from lumen_api.services.demo_service import DemoService

router = APIRouter(
    prefix="/api/v1/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)


@router.post(
    "/demo/reset",
    response_model=DemoResetResponse,
    summary="Restore the demo account to its seeded state (admin only, X-Admin-Token)",
)
async def reset_demo(
    demo_service: Annotated[DemoService, Depends(get_demo_service)],
) -> DemoResetResponse:
    result = await demo_service.seed()
    return DemoResetResponse(
        user_id=result.user_id,
        created_user=result.created_user,
        purged_rows=result.purged_rows,
        wallets=result.wallets,
        budgets=result.budgets,
        goals=result.goals,
    )
