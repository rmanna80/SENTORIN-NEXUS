"""Role-based + case-level authorization.

Two independent gates must both pass for case data:
  1. the user's role grants the permission code, and
  2. the user is a member of the case with sufficient case access
     (org admins do NOT get implicit case access; they must be added, and that is audited).

A case that the caller cannot see is reported as 404, never 403, so case existence
does not leak across membership boundaries.
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus_core.models import Case, CaseMembership, Permission, Role, User

PERMISSIONS: dict[str, str] = {
    "case.create": "Create cases",
    "case.read": "Read cases the user is a member of",
    "case.update": "Edit case details",
    "case.archive": "Archive cases",
    "case.members": "Manage case membership",
    "evidence.upload": "Upload evidence",
    "evidence.read": "View evidence and derived analysis",
    "evidence.download": "Download original evidence",
    "evidence.export": "Export evidence and reports",
    "evidence.annotate": "Annotate evidence and create derived artifacts",
    "analysis.run": "Run analysis jobs",
    "finding.review": "Approve / reject / annotate findings",
    "hypothesis.write": "Create and edit hypotheses",
    "report.create": "Generate reports",
    "report.approve": "Approve reports",
    "audit.read": "Read audit logs",
    "user.manage": "Manage users",
    "system.admin": "System administration and model management",
}

ROLE_MATRIX: dict[str, set[str]] = {
    "admin": {"user.manage", "system.admin", "audit.read", "case.create", "case.read", "case.members", "case.archive"},
    "supervisor": {"case.create", "case.read", "case.update", "case.archive", "case.members", "evidence.upload",
                   "evidence.read", "evidence.download", "evidence.export", "evidence.annotate", "analysis.run",
                   "finding.review", "hypothesis.write", "report.create", "report.approve", "audit.read"},
    "investigator": {"case.create", "case.read", "case.update", "case.members", "evidence.upload", "evidence.read",
                     "evidence.download", "evidence.export", "evidence.annotate", "analysis.run", "finding.review",
                     "hypothesis.write", "report.create"},
    "analyst": {"case.read", "evidence.read", "evidence.annotate", "analysis.run", "hypothesis.write", "report.create"},
    "viewer": {"case.read", "evidence.read"},
    "auditor": {"audit.read"},
}

# case access level -> permissions it can exercise inside that case (intersected with role)
CASE_ACCESS: dict[str, set[str] | None] = {
    "lead": None,  # everything the role allows
    "investigator": None,
    "collaborator": {"case.read", "evidence.read", "evidence.annotate", "analysis.run", "hypothesis.write",
                     "report.create", "evidence.upload"},
    "viewer": {"case.read", "evidence.read"},
}
MEMBER_MANAGERS = {"lead"}


def seed_roles(db: Session) -> None:
    perms = {p.code: p for p in db.execute(select(Permission)).scalars()}
    for code, desc in PERMISSIONS.items():
        if code not in perms:
            perms[code] = Permission(code=code, description=desc)
            db.add(perms[code])
    db.flush()
    roles = {r.name: r for r in db.execute(select(Role)).scalars()}
    for name, codes in ROLE_MATRIX.items():
        role = roles.get(name)
        if role is None:
            role = Role(name=name)
            db.add(role)
        role.permissions = [perms[c] for c in sorted(codes)]
    db.flush()


def user_permissions(user: User) -> set[str]:
    return {p.code for p in user.role.permissions}


def require(user: User, permission: str) -> None:
    if permission not in user_permissions(user):
        raise HTTPException(403, f"missing permission: {permission}")


def case_for(db: Session, user: User, case_id: str, permission: str = "case.read") -> Case:
    """Return the case if (and only if) the user may exercise ``permission`` on it."""
    row = db.execute(
        select(Case, CaseMembership.access)
        .join(CaseMembership, CaseMembership.case_id == Case.id)
        .where(Case.id == case_id, Case.org_id == user.org_id, CaseMembership.user_id == user.id)
    ).first()
    if row is None:
        raise HTTPException(404, "case not found")
    case, access = row
    require(user, permission)
    allowed = CASE_ACCESS.get(access, set())
    if allowed is not None and permission not in allowed:
        raise HTTPException(403, f"case access level '{access}' does not allow {permission}")
    if permission == "case.members" and access not in MEMBER_MANAGERS:
        raise HTTPException(403, "only a case lead can manage membership")
    return case


def member_case_ids(db: Session, user: User) -> list[str]:
    return list(db.execute(
        select(CaseMembership.case_id).join(Case, Case.id == CaseMembership.case_id)
        .where(CaseMembership.user_id == user.id, Case.org_id == user.org_id)
    ).scalars())
