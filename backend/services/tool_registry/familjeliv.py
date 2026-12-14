"""Familjeliv family organiser tools for F.R.E.J.A. (through Familjeliv's MCP server):
- `familjeliv_query`: read the family calendar, shopping list, meal plan, notes, recipes and members.
- `familjeliv_update`: add or delete events, add or check off shopping items, set a dinner, write a note.

Neither tool is allowed by default: they read and change the whole family's data, so the HUD
asks before running them until the user chooses Allow always.
"""

from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from ._registry import registry
from backend.services.familjeliv_service import familjeliv_service

NoteKind = Literal["note", "idea", "message"]


class FamiljelivQueryArgs(BaseModel):
    action: Literal["household", "calendar", "shopping_list", "meal_plan", "notes", "recipes"] = Field(
        description=(
            "What to read: 'household' (members with their ids, roles, settings), 'calendar' (events "
            "between start and end), 'shopping_list' (items with ids and whether they are checked off), "
            "'meal_plan' (dinner per day of a week), 'notes' (notes, ideas or messages), "
            "'recipes' (search the family's recipes and the shared recipe bank)."
        )
    )
    start: Optional[str] = Field(default=None, description="calendar: first day YYYY-MM-DD (default today).")
    end: Optional[str] = Field(default=None, description="calendar: last day YYYY-MM-DD (default a week after start).")
    week: Optional[str] = Field(default=None, description="meal_plan: ISO week such as 2026-W51 (default this week).")
    kind: Optional[NoteKind] = Field(default=None, description="notes: 'note' (default), 'idea' or 'message'.")
    query: Optional[str] = Field(default=None, description="recipes: search word (name, ingredient or tag).")


QUERY_TOOLS = {
    "household": ("get_household", ()),
    "calendar": ("list_events", ("start", "end")),
    "shopping_list": ("get_shopping_list", ()),
    "meal_plan": ("get_meal_plan", ("week",)),
    "notes": ("list_notes", ("kind",)),
    "recipes": ("search_recipes", ("query",)),
}


@registry.register(
    name="familjeliv_query",
    description=(
        "Read the family's shared organiser Familjeliv: calendar events, the shopping list, this week's "
        "dinners, notes/ideas/messages, recipes and household members."
    ),
    permission_key="freja_tool_familjeliv_query_allowed",
    args_schema=FamiljelivQueryArgs,
)
async def exec_familjeliv_query(args: dict) -> dict:
    action = args.get("action")
    if action not in QUERY_TOOLS:
        return {"ok": False, "error": f"Unknown action '{action}'. Use one of: {', '.join(QUERY_TOOLS)}."}
    tool, fields = QUERY_TOOLS[action]
    arguments = {f: args[f] for f in fields if args.get(f) is not None}
    if action == "calendar":
        arguments.setdefault("start", date.today().isoformat())
    if action == "notes":
        arguments.setdefault("kind", "note")
    return await familjeliv_service.call_tool(tool, arguments)


class FamiljelivUpdateArgs(BaseModel):
    action: Literal["add_event", "delete_event", "add_shopping_items", "check_shopping_item", "set_meal",
                    "add_note"] = Field(
        description=(
            "What to change: 'add_event' (title, date, optional time/end_date/end_time/place/who_id/repeat), "
            "'delete_event' (id), 'add_shopping_items' (items), 'check_shopping_item' (id, checked), "
            "'set_meal' (date, title or recipe_id), 'add_note' (text, optional kind and to_id)."
        )
    )
    id: Optional[int] = Field(default=None, description="delete_event / check_shopping_item: id from familjeliv_query.")
    title: Optional[str] = Field(default=None, description="add_event: event title. set_meal: the dish.")
    date: Optional[str] = Field(default=None, description="add_event / set_meal: YYYY-MM-DD.")
    time: Optional[str] = Field(default=None, description="add_event: start time HH:MM.")
    end_date: Optional[str] = Field(default=None, description="add_event: last day YYYY-MM-DD for multi-day events.")
    end_time: Optional[str] = Field(default=None, description="add_event: end time HH:MM.")
    place: Optional[str] = Field(default=None, description="add_event: where.")
    who_id: Optional[int] = Field(default=None, description="add_event: member id (from household); omit for the whole family.")
    repeat: Optional[str] = Field(default=None, description="add_event: 'none', 'daily', 'weekly', 'biweekly', 'monthly' or 'yearly'.")
    repeat_until: Optional[str] = Field(default=None, description="add_event: last repetition YYYY-MM-DD.")
    items: Optional[List[str]] = Field(default=None, description="add_shopping_items: e.g. ['2 l milk', 'bread'].")
    checked: Optional[bool] = Field(default=None, description="check_shopping_item: true = bought (default), false = undo.")
    recipe_id: Optional[int] = Field(default=None, description="set_meal: id of one of the family's recipes.")
    text: Optional[str] = Field(default=None, description="add_note: the text.")
    kind: Optional[NoteKind] = Field(default=None, description="add_note: 'note' (default), 'idea' or 'message'.")
    to_id: Optional[int] = Field(default=None, description="add_note: recipient member id for a message.")


# action -> (MCP tool, required fields, optional fields)
UPDATE_TOOLS = {
    "add_event": ("add_event", ("title", "date"),
                  ("time", "end_date", "end_time", "place", "who_id", "repeat", "repeat_until")),
    "delete_event": ("delete_event", ("id",), ()),
    "add_shopping_items": ("add_shopping_items", ("items",), ()),
    "check_shopping_item": ("set_shopping_item_checked", ("id",), ("checked",)),
    "set_meal": ("set_meal", ("date",), ("title", "recipe_id")),
    "add_note": ("add_note", ("text",), ("kind", "to_id")),
}


@registry.register(
    name="familjeliv_update",
    description=(
        "Change the family's shared organiser Familjeliv: add or delete calendar events, add items to or "
        "check items off the shopping list, set a day's dinner, or write a note, idea or message."
    ),
    permission_key="freja_tool_familjeliv_update_allowed",
    args_schema=FamiljelivUpdateArgs,
)
async def exec_familjeliv_update(args: dict) -> dict:
    action = args.get("action")
    if action not in UPDATE_TOOLS:
        return {"ok": False, "error": f"Unknown action '{action}'. Use one of: {', '.join(UPDATE_TOOLS)}."}
    tool, required, optional = UPDATE_TOOLS[action]
    missing = [f for f in required if args.get(f) in (None, "", [])]
    if missing:
        return {"ok": False, "error": f"'{action}' needs: {', '.join(missing)}."}
    arguments = {f: args[f] for f in required + optional if args.get(f) is not None}
    if action == "set_meal" and "title" not in arguments and "recipe_id" not in arguments:
        return {"ok": False, "error": "'set_meal' needs a title or a recipe_id."}
    if action == "check_shopping_item":
        arguments.setdefault("checked", True)
    if action == "add_note":
        arguments.setdefault("kind", "note")
    return await familjeliv_service.call_tool(tool, arguments)
