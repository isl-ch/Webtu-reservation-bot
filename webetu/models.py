from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Meal(StrEnum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"


@dataclass(frozen=True, slots=True)
class Restaurant:
    id: str
    name: str
    meals: tuple[str, ...] | None = None
    aliases: tuple[str, ...] = ()
    details: dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        # JSON-backed plans restore tuples as lists. Normalize them so saved
        # weekend choices behave exactly like fresh catalogue selections.
        object.__setattr__(self, "aliases", tuple(self.aliases))
        if self.meals is not None:
            object.__setattr__(self, "meals", tuple(self.meals))

    def supports(self, meal: Meal) -> bool:
        return self.meals is None or meal.value in self.meals


@dataclass(frozen=True, slots=True)
class ReservationResult:
    meal: Meal
    success: bool
    verified: bool
    reason: str | None = None
    dry_run: bool = False

