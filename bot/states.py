from aiogram.fsm.state import State, StatesGroup


class LoginFlow(StatesGroup):
    username = State()
    password = State()


class ReservationFlow(StatesGroup):
    selecting = State()
    breakfast = State()
    lunch = State()
    dinner = State()
    confirm = State()
    submitting = State()

