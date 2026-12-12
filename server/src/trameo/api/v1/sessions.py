"""Open sessions of one's own account (#148): see them, and sign them out.

A session is shown with the browser that opened it, when it signed in and when it was last
used. Signing a session out also closes its sync connections.
"""

from datetime import datetime

from fastapi import APIRouter, status
from pydantic import BaseModel

from trameo.api.errors import ApiError
from trameo.api.security import ServicesDep, SessionOnlyUser
from trameo.identity import SessionInfo

router = APIRouter(prefix="/me/sessions", tags=["auth"])


class SessionOut(BaseModel):
    id: str
    user_agent: str | None
    signed_in_at: datetime
    last_seen_at: datetime
    current: bool


def _out(session: SessionInfo, current: bytes) -> SessionOut:
    return SessionOut(
        id=session.id,
        user_agent=session.user_agent,
        signed_in_at=session.signed_in_at,
        last_seen_at=session.last_seen_at,
        current=session.digest == current,
    )


@router.get("", operation_id="listOwnSessions")
async def list_sessions(services: ServicesDep, user: SessionOnlyUser) -> list[SessionOut]:
    sessions = await services.identity.sessions(user.user.id)
    return [_out(s, user.session) for s in sessions]


@router.delete("/{session_id}", operation_id="closeOwnSession", status_code=204)
async def close_session(session_id: str, services: ServicesDep, user: SessionOnlyUser) -> None:
    """Signs out one of one's other sessions (this one signs out with `/auth/logout`)."""
    found = next(
        (s for s in await services.identity.sessions(user.user.id) if s.id == session_id), None
    )
    if found is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "session_not_found", "Session not found")
    if found.digest == user.session:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "current_session",
            "To end this session, sign out",
        )
    await services.identity.close_session(found.digest)
    services.revoke_session(found.digest)


@router.delete("", operation_id="closeOtherSessions", status_code=204)
async def close_other_sessions(services: ServicesDep, user: SessionOnlyUser) -> None:
    """Signs out every session of the account but this one."""
    others = [s for s in await services.identity.sessions(user.user.id) if s.digest != user.session]
    await services.identity.close_sessions(user.user.id, keep=user.session)
    for session in others:
        services.revoke_session(session.digest)
