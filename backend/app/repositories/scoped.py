"""Organisation-scoped data access helpers.

All tenant-owned records must be fetched through these helpers (or queries that include an
``organization_id == current_org`` predicate). A record belonging to another organisation is
reported as *not found* (404) rather than forbidden, so record existence is not leaked.
"""
from __future__ import annotations

from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

T = TypeVar("T")


def get_owned(db: Session, model: type[T], obj_id: int, org_id: int) -> T:
    obj = db.get(model, obj_id)
    if obj is None or getattr(obj, "organization_id", None) != org_id:
        raise HTTPException(404, f"{model.__name__} not found")
    return obj


def scoped(model, org_id: int) -> Select:
    return select(model).where(model.organization_id == org_id)


def paginate(db: Session, query: Select, page: int, page_size: int, serialize) -> dict:
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = db.scalars(query.offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [serialize(r) for r in rows], "total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size}
