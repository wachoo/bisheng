from fastapi import Depends, HTTPException, Query

from bisheng.company_board.domain.schemas.drilldown_range import DrilldownWindow
from bisheng.company_board.domain.services.drilldown_range import resolve_drilldown_window


def parse_detail_range(detail_range: str | None = None) -> DrilldownWindow | None:
    if detail_range is None:
        return None
    try:
        return resolve_drilldown_window(detail_range)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail="Invalid detail_range") from exc


def report_month(
    year: int | None = Query(None, ge=2000, le=2100),
    month: int | None = Query(None, ge=1, le=12),
    window: DrilldownWindow | None = Depends(parse_detail_range),
):
    if window is not None:
        return window.cutoff.year, window.cutoff.month, window
    if year is None or month is None:
        raise HTTPException(status_code=422, detail="year and month are required without detail_range")
    return year, month, None
