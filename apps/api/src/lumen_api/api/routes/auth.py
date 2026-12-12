from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from lumen_api.api.deps import get_auth_service, get_current_user, rate_limit_auth
from lumen_api.api.schemas import (
    AuthConfigResponse,
    AuthResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    ErrorResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    UserResponse,
)
from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.entities import User
from lumen_api.services.auth_service import AuthResult, AuthService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, *, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path="/api/v1/auth",
    )


def _clear_refresh_cookie(response: Response, *, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        path="/api/v1/auth",
    )


def _user_response(user: User, settings: Settings) -> UserResponse:
    return UserResponse.model_validate(user).model_copy(
        update={"is_demo": settings.is_demo_email(user.email)}
    )


def _auth_response(result: AuthResult, response: Response, settings: Settings) -> AuthResponse:
    _set_refresh_cookie(response, token=result.refresh_token, settings=settings)
    return AuthResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
        user=_user_response(result.user, settings),
    )


@router.get(
    "/config",
    response_model=AuthConfigResponse,
    summary="Public sign-in options: whether sign-up is open and whether a demo exists",
)
async def auth_config(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthConfigResponse:
    return AuthConfigResponse(
        registration_enabled=settings.registration_open,
        demo_enabled=settings.demo_mode_enabled and settings.demo_email_normalized is not None,
    )


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
    dependencies=[Depends(rate_limit_auth)],
)
async def register(
    payload: RegisterRequest,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    result = await auth_service.register(
        email=payload.email,
        password=payload.password,
        full_name=payload.full_name,
    )
    return _auth_response(result, response, settings)


@router.post(
    "/login",
    response_model=AuthResponse,
    responses={
        401: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
    dependencies=[Depends(rate_limit_auth)],
)
async def login(
    payload: LoginRequest,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    result = await auth_service.login(email=payload.email, password=payload.password)
    return _auth_response(result, response, settings)


@router.post(
    "/demo",
    response_model=AuthResponse,
    summary="Sign in to the shared demo account (demo mode only)",
    responses={
        404: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
    dependencies=[Depends(rate_limit_auth)],
)
async def enter_demo(
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    result = await auth_service.login_demo()
    return _auth_response(result, response, settings)


@router.post(
    "/refresh",
    response_model=AuthResponse,
    responses={
        401: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
    dependencies=[Depends(rate_limit_auth)],
)
async def refresh(
    request: Request,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    result = await auth_service.refresh(raw_refresh_token=raw_token)
    return _auth_response(result, response, settings)


@router.post(
    "/logout",
    response_model=MessageResponse,
    responses={429: {"model": ErrorResponse}},
    dependencies=[Depends(rate_limit_auth)],
)
async def logout(
    request: Request,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MessageResponse:
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    await auth_service.logout(raw_refresh_token=raw_token)
    _clear_refresh_cookie(response, settings=settings)
    return MessageResponse(message="Logged out successfully.")


@router.get(
    "/me",
    response_model=UserResponse,
    responses={401: {"model": ErrorResponse}},
)
async def me(
    current_user: Annotated[User, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserResponse:
    return _user_response(current_user, settings)


@router.post(
    "/change-password",
    response_model=MessageResponse,
    summary="Change the signed-in user's password; other sessions are signed out",
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
    dependencies=[Depends(rate_limit_auth)],
)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    await auth_service.change_password(
        user=current_user,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return MessageResponse(message="Password changed. Other sessions have been signed out.")


@router.delete(
    "/account",
    response_model=MessageResponse,
    summary="Permanently delete the signed-in user's account and all of its data",
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
    dependencies=[Depends(rate_limit_auth)],
)
async def delete_account(
    payload: DeleteAccountRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MessageResponse:
    await auth_service.delete_account(user=current_user, password=payload.password)
    _clear_refresh_cookie(response, settings=settings)
    return MessageResponse(message="Account and all of its data deleted.")
