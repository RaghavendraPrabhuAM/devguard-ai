from fastapi import APIRouter, HTTPException, Request, status

from app.api.deps import CurrentUser, DbDep, SettingsDep
from app.core.ratelimit import limit_by_ip
from app.core.security import create_token
from app.schemas import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.services import audit, users

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_for(settings, user) -> TokenResponse:
    return TokenResponse(
        access_token=create_token(settings, str(user.id)),
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[limit_by_ip("register", 5, 3600)],
)
def register(body: RegisterRequest, db: DbDep, settings: SettingsDep, request: Request):
    if not settings.allow_password_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password sign-up is disabled")
    try:
        user = users.create_user(db, body.email, body.password, body.name)
    except users.EmailAlreadyRegistered:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None
    audit.record(
        db,
        "user.register",
        actor_user_id=user.id,
        actor_label="user",
        target_type="user",
        target_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return _token_for(settings, user)


@router.post("/login", response_model=TokenResponse, dependencies=[limit_by_ip("login", 10, 300)])
def login(body: LoginRequest, db: DbDep, settings: SettingsDep, request: Request):
    user = users.authenticate(db, body.email, body.password)
    ip = request.client.host if request.client else None
    if user is None:
        # Same message for unknown email and wrong password: no account enumeration.
        audit.record(db, "user.login_failed", details={"email": body.email.lower()}, ip_address=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    audit.record(
        db,
        "user.login",
        actor_user_id=user.id,
        actor_label="user",
        target_type="user",
        target_id=user.id,
        ip_address=ip,
    )
    db.commit()
    return _token_for(settings, user)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user
