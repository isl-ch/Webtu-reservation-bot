"""The restaurant catalogue returned for one authenticated student."""

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from webetu.models import Meal, Restaurant


@dataclass(frozen=True, slots=True)
class RestaurantCatalog:
    student_id: str = field(repr=False)
    fetched_at: datetime
    restaurants: tuple[Restaurant, ...]

    @property
    def by_id(self) -> dict[str, Restaurant]:
        return {restaurant.id: restaurant for restaurant in self.restaurants}

    def for_meal(self, meal: Meal) -> list[Restaurant]:
        return [restaurant for restaurant in self.restaurants if restaurant.supports(meal)]

    @classmethod
    def from_response(cls, student_id: str, payload: Any) -> "RestaurantCatalog":
        data = payload.get("data", payload) if isinstance(payload, dict) else payload
        rows = data.get("depots") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("WebEtu returned an invalid restaurant list")
        restaurants = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("WebEtu returned an invalid restaurant entry")
            identifier = row.get("id", row.get("idDepot"))
            names = tuple(str(row[key]) for key in (
                "nameAR", "nameFR", "nameEN", "depot_ar", "depot_fr",
                "libelleAr", "libelleFr", "name_ar", "name",
            ) if row.get(key))
            if identifier is None or not names or str(identifier) in seen:
                raise ValueError("WebEtu returned a missing or duplicate restaurant identifier/name")
            seen.add(str(identifier))
            has_availability = any(meal.value in row for meal in Meal)
            meals = tuple(meal.value for meal in Meal if row.get(meal.value) is True)
            restaurants.append(Restaurant(
                str(identifier), names[0], meals if has_availability else None,
                names, deepcopy(row),
            ))
        return cls(student_id, datetime.now(timezone.utc), tuple(restaurants))
