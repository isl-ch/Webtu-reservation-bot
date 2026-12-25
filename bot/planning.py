"""Calendar-day restaurant plans; Algeria's weekend is Friday/Saturday."""

from datetime import date

from webetu.models import Meal, Restaurant


def day_group(day: date) -> str:
    return "weekend" if day.weekday() in (4, 5) else "weekday"


def selection_steps(dates: list[str]) -> list[list[str]]:
    groups = {day_group(date.fromisoformat(day)) for day in dates}
    return [[meal.value, group] for meal in Meal
            for group in ("weekday", "weekend") if group in groups]


def meal_plan(data: dict, meal: Meal) -> dict[date, Restaurant]:
    return {date.fromisoformat(day): Restaurant(**data["selections"][meal.value][day_group(date.fromisoformat(day))])
            for day in data["dates"]}


def plan_label(plan: dict[date, Restaurant]) -> str:
    return "; ".join(f"{day:%a %Y-%m-%d}: {restaurant.name}" for day, restaurant in sorted(plan.items()))
