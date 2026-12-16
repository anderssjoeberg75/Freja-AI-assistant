"""RoburformaAI Health and Training tools for F.R.E.J.A.:
- `roburformaai_query`: Retrieve workout history, upcoming PT plans, health summaries (HRV, sleep, steps, recovery), body composition, and profile from RoburformaAI.
- `roburformaai_log_workout`: Log a completed workout session (running, cycling, strength, Les Mills, etc.) to RoburformaAI.
- `roburformaai_log_body_metrics`: Log weight, body fat %, muscle mass, or blood pressure measurements to RoburformaAI.
"""

from typing import Optional
from datetime import date
from pydantic import BaseModel, Field

from ._registry import registry
from backend.services.roburformaai_service import roburformaai_service


class RoburformaQueryArgs(BaseModel):
    action: Optional[str] = Field(
        default="summary",
        description=(
            "Action to perform: 'summary' (holistic overview of health, profile, plan and recent workouts), "
            "'get_health_summary' (steps, sleep, HRV, stress, Body Battery, resting HR), "
            "'list_activities' (recent workouts from Garmin, Hevy, MyWhoosh, Strava, manual), "
            "'get_training_plan' (upcoming PT planned workouts & Les Mills recommendations), "
            "'get_profile' (user profile, marathon goals, injuries, AI recovery & health analysis), "
            "'get_body_composition' (weight, body fat %, muscle mass, blood pressure), "
            "or 'get_nutrition_summary' (calories, macros, meals, water)."
        ),
    )
    days: Optional[int] = Field(
        default=None,
        description="Number of days of history or upcoming days to query (e.g. 7, 14, 30).",
    )
    limit: Optional[int] = Field(
        default=None,
        description="Maximum number of workout activities to return (e.g. 10, 25).",
    )
    date: Optional[str] = Field(
        default=None,
        description="Target date in YYYY-MM-DD format (for nutrition or specific day queries).",
    )


@registry.register(
    name="roburformaai_query",
    description=(
        "Query RoburformaAI health, workout plans, training logs, exercises, recovery and physical performance data. "
        "Allows checking steps, sleep, HRV, resting HR, Body Battery, upcoming PT workouts, Garmin/Strava/MyWhoosh activities, "
        "body weight, blood pressure, and marathon training goals."
    ),
    permission_key="freja_tool_roburformaai_query_allowed",
    args_schema=RoburformaQueryArgs,
)
async def exec_roburformaai_query(args: dict) -> dict:
    action = (args.get("action") or "summary").strip().lower()
    days = args.get("days")
    limit = args.get("limit")
    target_date = args.get("date")

    if action in ("summary", "overview", "all"):
        return await roburformaai_service.get_overview()

    if action == "get_health_summary":
        params = {}
        if days:
            params["days"] = int(days)
        return await roburformaai_service.call_mcp("get_health_summary", params)

    if action in ("list_activities", "activities", "workouts"):
        params = {}
        if days:
            params["days"] = int(days)
        if limit:
            params["limit"] = int(limit)
        return await roburformaai_service.call_mcp("list_activities", params)

    if action in ("get_training_plan", "training_plan", "plan"):
        params = {}
        if days:
            params["days"] = int(days)
        return await roburformaai_service.call_mcp("get_training_plan", params)

    if action in ("get_profile", "profile"):
        return await roburformaai_service.call_mcp("get_profile", {})

    if action in ("get_body_composition", "body_composition", "body"):
        params = {}
        if days:
            params["days"] = int(days)
        return await roburformaai_service.call_mcp("get_body_composition", params)

    if action in ("get_nutrition_summary", "nutrition", "diet"):
        params = {}
        if target_date:
            params["date"] = str(target_date)
        if days:
            params["days"] = int(days)
        return await roburformaai_service.call_mcp("get_nutrition_summary", params)

    # No pass-through of other names: roburformaai_query is allowed by default and presented as
    # read-only, so a model-chosen action must never reach arbitrary (possibly writing) remote
    # MCP tools (#144). Writes go through roburformaai_log_workout / _log_body_metrics.
    return {
        "ok": False,
        "error": (
            f"Unknown action '{action}'. Use one of: get_overview, get_health_summary, list_activities, "
            "get_training_plan, get_profile, get_body_composition, get_nutrition_summary."
        ),
    }


class LogWorkoutArgs(BaseModel):
    activity_name: str = Field(
        description="Name or title of the workout (e.g. 'Löpning 5 km', 'MyWhoosh tempo', 'Styrkepass överkropp')."
    )
    duration_minutes: float = Field(
        description="Workout duration in minutes (e.g. 30, 45, 60)."
    )
    activity_type: Optional[str] = Field(
        default="running",
        description="Category: 'running', 'cycling', 'strength_training', 'les_mills', or 'fitness_equipment'.",
    )
    date: Optional[str] = Field(
        default=None,
        description="Workout date YYYY-MM-DD (defaults to today).",
    )
    start_time: Optional[str] = Field(
        default="12:00",
        description="Start time HH:MM (default 12:00).",
    )
    distance_km: Optional[float] = Field(
        default=None,
        description="Distance covered in kilometers (optional).",
    )
    calories: Optional[int] = Field(
        default=None,
        description="Estimated active calories burned (optional).",
    )
    feel: Optional[str] = Field(
        default=None,
        description="How the workout felt (e.g. 'stark', 'bra', 'sliten', 'tungt', 'lätt').",
    )
    rpe: Optional[int] = Field(
        default=None,
        description="Rate of Perceived Exertion (1 = very light, 10 = maximum effort).",
    )
    notes: Optional[str] = Field(
        default=None,
        description="Detailed notes about the workout session.",
    )


@registry.register(
    name="roburformaai_log_workout",
    description="Log a completed workout session (running, cycling, strength training, Les Mills) to RoburformaAI.",
    permission_key="freja_tool_roburformaai_log_workout_allowed",
    args_schema=LogWorkoutArgs,
)
async def exec_roburformaai_log_workout(args: dict) -> dict:
    activity_name = (args.get("activity_name") or "").strip()
    if not activity_name:
        return {"ok": False, "error": "Missing 'activity_name' for workout logging."}

    duration = float(args.get("duration_minutes") or 30.0)
    workout_date = (args.get("date") or "").strip() or str(date.today())

    payload = {
        "activity_name": activity_name,
        "duration_minutes": duration,
        "date": workout_date,
        "start_time": args.get("start_time") or "12:00",
        "activity_type": args.get("activity_type") or "running",
    }
    if args.get("distance_km") is not None:
        payload["distance_km"] = float(args["distance_km"])
    if args.get("calories") is not None:
        payload["calories"] = int(args["calories"])
    if args.get("feel"):
        payload["feel"] = str(args["feel"])
    if args.get("rpe") is not None:
        payload["rpe"] = int(args["rpe"])
    if args.get("notes"):
        payload["notes"] = str(args["notes"])

    return await roburformaai_service.call_mcp("log_manual_workout", payload)


class LogBodyMetricsArgs(BaseModel):
    date: Optional[str] = Field(
        default=None,
        description="Measurement date YYYY-MM-DD (defaults to today).",
    )
    weight_kg: Optional[float] = Field(
        default=None,
        description="Body weight in kg (e.g. 97.5).",
    )
    body_fat_pct: Optional[float] = Field(
        default=None,
        description="Body fat percentage (e.g. 24.5).",
    )
    muscle_mass_kg: Optional[float] = Field(
        default=None,
        description="Muscle mass in kg (e.g. 69.0).",
    )
    systolic_bp: Optional[int] = Field(
        default=None,
        description="Systolic blood pressure in mmHg (e.g. 130).",
    )
    diastolic_bp: Optional[int] = Field(
        default=None,
        description="Diastolic blood pressure in mmHg (e.g. 85).",
    )


@registry.register(
    name="roburformaai_log_body_metrics",
    description="Log body weight, body fat %, muscle mass, or blood pressure to RoburformaAI.",
    permission_key="freja_tool_roburformaai_log_body_metrics_allowed",
    args_schema=LogBodyMetricsArgs,
)
async def exec_roburformaai_log_body_metrics(args: dict) -> dict:
    measure_date = (args.get("date") or "").strip() or str(date.today())
    payload = {"date": measure_date}

    for k in ("weight_kg", "body_fat_pct", "muscle_mass_kg", "systolic_bp", "diastolic_bp"):
        if args.get(k) is not None:
            payload[k] = args[k]

    if len(payload) == 1:
        return {"ok": False, "error": "No metrics provided to log (e.g. weight_kg, blood pressure)."}

    return await roburformaai_service.call_mcp("log_body_metrics", payload)
