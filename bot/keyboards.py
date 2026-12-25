from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from webetu.models import Restaurant


def restaurant_keyboard(meal: str, restaurants: list[Restaurant]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=r.name, callback_data=f"pick:{meal}:{index}")]
        for index, r in enumerate(restaurants)
    ])


def confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Confirm reservations", callback_data="reserve:confirm"),
        InlineKeyboardButton(text="❌ Cancel", callback_data="reserve:cancel"),
    ]])


def retry_keyboard(cycle_id: int, failed: list[str]) -> InlineKeyboardMarkup | None:
    if not failed:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"Retry {meal}", callback_data=f"retry:{cycle_id}:{meal}")]
        for meal in failed
    ])

