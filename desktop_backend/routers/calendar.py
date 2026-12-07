from datetime import date

from fastapi import HTTPException, Query

from desktop_backend.schemas import CalendarMovePayload, CalendarPlanPayload


def register_routes(app, context, protected, *, calendar) -> None:
    @app.get("/api/calendar", dependencies=protected)
    def calendar_overview(
        start: str = Query(default="", max_length=64),
        end: str = Query(default="", max_length=64),
    ) -> dict:
        return calendar.overview(start, end)

    @app.post("/api/calendar/move", dependencies=protected)
    def calendar_move(payload: CalendarMovePayload) -> dict:
        try:
            return calendar.move(
                [move.model_dump() for move in payload.moves],
                allow_over_limit=payload.allow_over_limit,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Không tìm thấy video trong Trung tâm đăng.")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/api/calendar/plan", dependencies=protected)
    def calendar_plan(payload: CalendarPlanPayload) -> dict:
        try:
            return calendar.plan(
                [video.model_dump() for video in payload.videos],
                start_day=date.fromisoformat(payload.start_day),
                per_day=payload.per_day,
                day_step=payload.day_step,
                hours=payload.hours,
                window_start=payload.window_start,
                window_end=payload.window_end,
                jitter_minutes=payload.jitter_minutes,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
