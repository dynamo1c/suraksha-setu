"""What belongs to the active emergency: everything within SCOPE_M of its boundary.

One emergency is active at a time, but shelters, road blocks and AI-risk corridors from other
places (Chennai's demo set during a Bangalore emergency) stay in the database. Allocation, the
dashboard and the phones only look at what is in scope, so other places never mix in.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select

from .. import models as m

SCOPE_M = 3000          # people near the edge may walk to a shelter just outside the boundary


def _zone_geog(em: m.Emergency):
    return select(func.Geography(m.Emergency.zone)).where(m.Emergency.id == em.id).scalar_subquery()


def within(col, em: Optional[m.Emergency]):
    """SQL condition: geometry column `col` is within SCOPE_M of the emergency boundary (True if none)."""
    if em is None or em.zone is None:
        return True
    return func.ST_DWithin(func.Geography(col), _zone_geog(em), SCOPE_M)


def shelter_ids(db, em: Optional[m.Emergency]) -> Optional[set[int]]:
    """Ids of shelters in scope, or None when there is no active emergency boundary (= everything)."""
    if em is None or em.zone is None:
        return None
    return set(db.scalars(select(m.Shelter.id).where(within(m.Shelter.location, em))).all())


def zone_shape(em: Optional[m.Emergency]):
    """Shapely polygon of the boundary grown by ~SCOPE_M (degrees, fine for the 'is this near' test)."""
    if em is None or em.zone is None:
        return None
    from .geom import to_shape
    return to_shape(em.zone).buffer(SCOPE_M / 111_000)
