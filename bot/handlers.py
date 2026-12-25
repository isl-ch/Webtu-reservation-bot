from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import date, datetime
import json
import time
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.keyboards import confirm_keyboard, restaurant_keyboard, retry_keyboard
from bot.states import LoginFlow, ReservationFlow
from bot.planning import day_group, selection_steps, meal_plan, plan_label
from config import Settings
from database.database import Database
from webetu import Meal, Restaurant, WebEtuClient
from webetu.models import ReservationResult
from webetu.client import WebEtuError

router = Router(name="webetu")
PROMPTS = {
    Meal.BREAKFAST: "🥐 Where would you like to reserve breakfast?",
    Meal.LUNCH: "🍔 Where would you like to reserve lunch?",
    Meal.DINNER: "🌙 Where would you like to reserve dinner?",
}
EMOJI = {Meal.BREAKFAST: "🥐", Meal.LUNCH: "🍔", Meal.DINNER: "🌙"}


async def begin(message: Message, state: FSMContext, client: WebEtuClient) -> None:
    await state.clear()
    try:
        restaurants = await client.restaurants(refresh=True)
        dates = await client.eligible_dates()
    except WebEtuError as exc:
        await message.answer(f"WebEtu is unavailable: {exc}")
        return
    by_meal = {meal.value: [asdict(r) for r in restaurants if r.supports(meal)] for meal in Meal}
    if any(not choices for choices in by_meal.values()):
        await message.answer("WebEtu has no available restaurant for one of the meals. Try again later.")
        return
    await state.update_data(restaurants_by_meal=by_meal, dates=[d.isoformat() for d in dates])
    steps = selection_steps([d.isoformat() for d in dates])
    await state.update_data(dry_run=client.settings.dry_run, steps=steps, step=0, selections={})
    await state.set_state(ReservationFlow.selecting)
    text, keyboard = selection_prompt(await state.get_data())
    await message.answer(text, reply_markup=keyboard)


def selection_prompt(data):
    meal, group = data["steps"][data["step"]]
    days = [day for day in data["dates"] if day_group(date.fromisoformat(day)) == group]
    label = "Weekend (Friday/Saturday)" if group == "weekend" else "Weekday (Sunday–Thursday)"
    return (PROMPTS[Meal(meal)] + f"\n{label}: " + ", ".join(days),
            restaurant_keyboard(f"{meal}:{group}", [Restaurant(**r) for r in data["restaurants_by_meal"][meal]]))


@router.message(Command("start"))
async def start(message: Message, settings: Settings) -> None:
    await message.answer(
        "I configure three independent WebEtu meal reservations after your explicit confirmation.\n\n"
        "Use /login to check authentication or /reserve to begin.\n"
        + ("🧪 Dry-run mode: reservations are simulated." if settings.dry_run else
           "🔴 Live mode: confirming submits real meal reservations to WebEtu.")
    )


@router.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer(
        "/start — Introduce the bot and show its current reservation mode.\n"
        "/unlock — Enter the bot access password to authorize your Telegram account.\n"
        "/login — Enter your own WebEtu username and password; save them encrypted.\n"
        "/reserve — Choose breakfast, lunch and dinner restaurants for the next three calendar days, "
        "with separate weekday and weekend choices when needed, then review and explicitly confirm.\n"
        "/status — Show your authentication, reservation mode and next reminder day.\n"
        "/history — Show your previous reservation attempts and results.\n"
        "/cancel — Cancel the current login or reservation configuration; submitted meals are not deleted.\n"
        "/help — Show this command guide.\n\n"
        "Use private chat only. Dry-run makes no reservations. In live mode, confirmation submits "
        "three independent meal requests. Retry buttons retry only failed meals, after checking WebEtu history.\n"
        "Reminders arrive on your last successfully reserved day in the configured local timezone, "
        "when the server is online. Login messages pass through Telegram; deletion is attempted, not guaranteed."
    )


@router.message(Command("unlock"))
async def already_unlocked(message: Message) -> None:
    await message.answer("Your Telegram account is already authorized. Use /login to connect your own WebEtu account.")


@router.message(Command("login"))
async def login(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(LoginFlow.username)
    await state.update_data(login_expires_at=time.monotonic() + 300)
    await message.answer(
        "Send your WebEtu registration number, then I’ll ask for your password.\n"
        "These messages pass through Telegram. I’ll try to delete them and save your login "
        "encrypted on this server so it works after restarts.\n"
        "This login prompt expires in 5 minutes. Use /cancel to stop."
    )


@router.message(Command("reserve"))
async def reserve(message: Message, state: FSMContext, client: WebEtuClient) -> None:
    await begin(message, state, client)


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Current login or reservation configuration cancelled. Submitted reservations are unchanged.")


@router.message(Command("status"))
async def status(message: Message, client: WebEtuClient, settings: Settings, db: Database) -> None:
    last = await db.get_setting("last_successful_cycle_at")
    catalog = client.restaurant_catalog
    coverage = await db.reminder_coverage()
    await message.answer(
        f"Authentication: {'ready' if client.authenticated else 'not checked'}\n"
        f"Mode: {'DRY RUN' if settings.dry_run else 'LIVE'}\n"
        f"Restaurants loaded: {len(catalog.restaurants) if catalog else 0}\n"
        f"Remind on last reserved day: {coverage or 'no successful live cycle yet'} ({settings.timezone})\n"
        f"Last successful cycle: {last or 'none'}"
    )


@router.message(Command("history"))
async def history(message: Message, db: Database) -> None:
    rows = await db.recent_history()
    if not rows:
        await message.answer("No reservation history yet.")
        return
    grouped: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["id"]].append(row)
    blocks = []
    for cycle_id, items in grouped.items():
        first = items[0]
        lines = [f"Cycle #{cycle_id} — {first['status']}" + (" (dry-run)" if first["dry_run"] else "")]
        for item in items:
            if item["meal"]:
                lines.append(f"{item['meal']}: {item['attempt_status']} — {item['restaurant_name']}" + (f" ({item['reason']})" if item["reason"] else ""))
        blocks.append("\n".join(lines))
    await message.answer("\n\n".join(blocks))


@router.callback_query(F.data.startswith("pick:"))
async def pick(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    parts = callback.data.split(":")
    steps, step = data.get("steps", []), data.get("step", 0)
    if (len(parts) != 4 or await state.get_state() != ReservationFlow.selecting.state
            or not 0 <= step < len(steps) or parts[1:3] != steps[step]):
        await callback.answer("This selection is no longer active.", show_alert=True)
        return
    _, meal_name, group, index_text = parts
    restaurants = data.get("restaurants_by_meal", {}).get(meal_name, [])
    try:
        index = int(index_text)
        if index < 0:
            raise IndexError
        selected = restaurants[index]
    except (ValueError, IndexError):
        await callback.answer("Restaurant list changed. Start again.", show_alert=True)
        return
    selections = data["selections"]
    selections.setdefault(meal_name, {})[group] = selected
    next_step = data["step"] + 1
    await state.update_data(selections=selections, step=next_step)
    await callback.answer()
    if next_step == len(data["steps"]):
        await state.set_state(ReservationFlow.confirm)
        current = await state.get_data()
        await callback.message.edit_text(
            "📋 Your reservation configuration:\n\n📅 Reservation dates: "
            + ", ".join(current["dates"]) + "\n\n"
            + "\n".join(f"{EMOJI[meal]} {meal.value.title()} — {plan_label(meal_plan(current, meal))}"
                        for meal in Meal) + "\n\n"
            + ("🧪 Dry-run: no reservations will be submitted.\n" if current["dry_run"] else
               "🔴 Live: confirmation will submit three real meal requests.\n")
            + "Would you like to proceed?",
            reply_markup=confirm_keyboard(),
        )
        return
    text, keyboard = selection_prompt(await state.get_data())
    await callback.message.edit_text(text, reply_markup=keyboard)


@router.callback_query(F.data == "reserve:cancel")
async def cancel_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await callback.message.edit_text("Reservation configuration cancelled.")


@router.callback_query(F.data == "reserve:confirm")
async def confirm(callback: CallbackQuery, state: FSMContext, client: WebEtuClient, db: Database) -> None:
    if await state.get_state() != ReservationFlow.confirm.state:
        await callback.answer("This confirmation is no longer active.", show_alert=True)
        return
    await state.set_state(ReservationFlow.submitting)
    await callback.answer()
    await callback.message.edit_text("Processing three independent meal reservations…")
    data = await state.get_data()
    try:
        dates = await client.eligible_dates()
        if [d.isoformat() for d in dates] != data.get("dates"):
            raise WebEtuError("The reservation window changed; use /reserve to review the new dates")
        cycle_id = await db.create_cycle([d.isoformat() for d in dates], client.settings.dry_run)
        results = []
        for meal in Meal:
            plan = meal_plan(data, meal)
            restaurant = plan[dates[0]]
            label = plan_label(plan)
            saved_plan = {day.isoformat(): asdict(r) for day, r in plan.items()}
            await db.record_attempt(cycle_id, meal.value, restaurant.id, restaurant.name,
                                    "pending", "Awaiting submission/verification", plan=saved_plan)
            try:
                result = await client.reserve_plan(meal, plan)
            except WebEtuError as exc:
                result = ReservationResult(meal, False, False, str(exc))
            results.append((meal, label, result))
            await db.record_attempt(cycle_id, meal.value, restaurant.id, label,
                                    "success" if result.success and result.verified else "failed", result.reason)
        failed = [meal.value for meal, _, result in results if not (result.success and result.verified)]
        await db.finish_cycle(cycle_id, "partial" if failed else "success")
        if not failed and not client.settings.dry_run:
            await db.set_setting("last_successful_cycle_at", datetime.now(ZoneInfo(client.settings.timezone)).isoformat())
        lines = ["📋 WebEtu Reservation Results", "", "📅 Reservation dates: " + ", ".join(d.isoformat() for d in dates), ""]
        for meal, label, result in results:
            mark = "✅" if result.success and result.verified else "❌"
            lines.extend([f"{EMOJI[meal]} {meal.value.title()} — {label}", f"{mark} {result.reason or ('Successfully reserved' if result.success else 'Failed')}", ""])
        lines.append("Dry-run only: nothing was submitted." if client.settings.dry_run else "Your reservations have been processed.")
        await callback.message.edit_text("\n".join(lines), reply_markup=retry_keyboard(cycle_id, failed))
    except WebEtuError as exc:
        await callback.message.edit_text(f"Reservation cycle stopped safely: {exc}")
    finally:
        await state.clear()


@router.callback_query(F.data.startswith("retry:"))
async def retry_failed(callback: CallbackQuery, client: WebEtuClient, db: Database) -> None:
    try:
        _, cycle_text, meal_text = callback.data.split(":", 2)
        cycle_id = int(cycle_text)
        meal = Meal(meal_text)
    except (ValueError, AttributeError):
        await callback.answer("Invalid retry request.", show_alert=True)
        return
    context = await db.retry_context(cycle_id, meal.value)
    if not context:
        await callback.answer("Reservation attempt was not found.", show_alert=True)
        return
    if context["status"] == "success":
        await callback.answer("This meal already succeeded; it will not be duplicated.", show_alert=True)
        return
    if bool(context["dry_run"]) != client.settings.dry_run:
        await callback.answer("Mode changed. Start a new /reserve configuration.", show_alert=True)
        return
    await callback.answer()
    restaurant = Restaurant(context["restaurant_id"], context["restaurant_name"])
    dates = [date.fromisoformat(item) for item in json.loads(context["dates_json"])]
    plan = ({date.fromisoformat(day): Restaurant(**raw) for day, raw in json.loads(context["plan_json"]).items()}
            if context.get("plan_json") else {day: restaurant for day in dates})
    if sorted(plan) != sorted(dates):
        await callback.message.answer("Saved date choices are incomplete. Start /reserve again.")
        return
    try:
        result = await client.reserve_plan(meal, plan)
    except WebEtuError as exc:
        await callback.message.answer(f"Retry stopped safely: {exc}")
        return
    success = result.success and result.verified
    await db.record_attempt(cycle_id, meal.value, restaurant.id, restaurant.name,
                            "success" if success else "failed", result.reason)
    failed = await db.failed_meals(cycle_id)
    await db.finish_cycle(cycle_id, "partial" if failed else "success")
    if not failed and not client.settings.dry_run:
        await db.set_setting("last_successful_cycle_at", datetime.now(ZoneInfo(client.settings.timezone)).isoformat())
    mark = "✅" if success else "❌"
    await callback.message.answer(
        f"{mark} Retry {meal.value} — {restaurant.name}\n{result.reason or ('Successfully reserved' if success else 'Failed')}",
        reply_markup=retry_keyboard(cycle_id, failed),
    )


async def delete_login_message(message: Message) -> None:
    try:
        await message.delete()
    except TelegramAPIError:
        await message.answer("I couldn't delete your credential message. Please delete it manually.")


async def login_prompt_valid(message: Message, state: FSMContext) -> bool:
    data = await state.get_data()
    if time.monotonic() > data.get("login_expires_at", 0):
        await state.clear()
        await message.answer("Login prompt expired. Send /login to begin again.")
        return False
    return True


@router.message(LoginFlow.username, F.text)
async def login_username(message: Message, state: FSMContext) -> None:
    await delete_login_message(message)
    if not await login_prompt_valid(message, state):
        return
    username = message.text.strip()
    if not username or len(username) > 128 or any(c in username for c in "\r\n\x00"):
        await message.answer("Send your registration number as one line of text.")
        return
    await state.update_data(login_username=username)
    await state.set_state(LoginFlow.password)
    await message.answer("Now send your WebEtu password as a separate message. Use /cancel to stop.")


@router.message(LoginFlow.password, F.text)
async def login_password(message: Message, state: FSMContext, client: WebEtuClient) -> None:
    await delete_login_message(message)
    if not await login_prompt_valid(message, state):
        return
    password = message.text
    if not password or len(password) > 1024 or "\x00" in password:
        await message.answer("Send a valid password as plain text, or use /cancel.")
        return
    data = await state.get_data()
    username = data.get("login_username")
    # Never put passwords into FSM storage, logs, or outgoing messages.
    await state.clear()
    try:
        await client.authenticate(username, password, remember=True)
        catalog = client.restaurant_catalog
        counts = ", ".join(f"{meal.value}: {len(catalog.for_meal(meal))}" for meal in Meal)
        await message.answer(
            f"✅ Signed in. Login saved encrypted. Loaded {len(catalog.restaurants)} restaurants.\n"
            + counts + "\nUse /reserve to choose your meals."
        )
    except WebEtuError as exc:
        await message.answer(f"❌ Login failed: {exc}\nSend /login to try again.")
    finally:
        password = None


@router.message(LoginFlow.username, ~F.text)
@router.message(LoginFlow.password, ~F.text)
async def login_requires_text(message: Message) -> None:
    await message.answer("Please send plain text for login, or /cancel.")


@router.message()
async def unrecognized_message(message: Message) -> None:
    # A fallback also ensures the access middleware receives password replies
    # before the user has a WebEtu login state.
    await message.answer("Use /help for commands or /login to connect your WebEtu account.")

