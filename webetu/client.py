from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
import json
import time
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from config import Settings
from webetu.api_contract import (
    CONTRACT_VERIFIED,
    CURRENT_YEAR_PATH,
    DIA_PATH_TEMPLATE,
    HISTORY_PATH,
    HOUSING_PATH_TEMPLATE,
    LOGIN_PATH,
    MEAL_TYPE_IDS,
    ONOU_BASE_URL,
    ONOU_LOGIN_PATH,
    RESERVE_PATH,
    RESTAURANTS_PATH,
    WEBETU_BASE_URL,
    WEBETU_INFOS_BASE_URL,
    WILAYA_PATH_TEMPLATE,
)
from webetu.models import Meal, ReservationResult, Restaurant
from webetu.signing import signed_request
from webetu.restaurants import RestaurantCatalog
from webetu.authentication import CredentialStore, CredentialStoreError


class WebEtuError(RuntimeError):
    pass


class WebEtuClient:
    """WebEtu boundary. Dry-run is usable; live calls require a verified adapter."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self._authenticated = False
        self._token: str | None = None
        self._webetu_token: str | None = None
        self._uuid: str | None = None
        self._wilaya: int | str | None = None
        self._residence: int | str | None = None
        self._server_clock_offset = 0.0
        self._reservation_lock = asyncio.Lock()
        self._restaurant_catalog: RestaurantCatalog | None = None
        self._credential_store = (
            CredentialStore(settings.credentials_path, settings.credentials_key_path, settings.authorized_user_id)
            if settings.credentials_path and settings.credentials_key_path else None
        )
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False,
            transport=transport,
            headers={"Accept": "application/json"},
            event_hooks={"response": [self._observe_server_clock]},
        )

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def restaurant_catalog(self) -> RestaurantCatalog | None:
        return self._restaurant_catalog if self._authenticated else None

    def _clear_session(self) -> None:
        self._authenticated = False
        self._token = None
        self._webetu_token = None
        self._uuid = None
        self._wilaya = None
        self._residence = None
        self._restaurant_catalog = None

    async def authenticate(self, username: str | None = None, password: str | None = None,
                           *, remember: bool = False) -> None:
        self._clear_session()
        try:
            if username is None and password is None:
                stored = self._credential_store.load() if self._credential_store else None
                username, password = stored or (self.settings.webetu_username, self.settings.webetu_password)
            if not username or not password:
                raise WebEtuError("No WebEtu login saved. Send /login in your private chat with the bot")
            await self._login(username, password)
            await self.restaurants(refresh=True)
            if remember:
                if not self._credential_store:
                    raise WebEtuError("Encrypted credential storage is not configured on this server")
                self._credential_store.save(username, password)
        except CredentialStoreError as exc:
            self._clear_session()
            raise WebEtuError(str(exc)) from exc
        except BaseException:
            self._clear_session()
            raise

    async def _login(self, username: str, password: str) -> None:
        if not CONTRACT_VERIFIED:
            raise WebEtuError("Live WebEtu API contract has not been verified; use dry-run mode")
        try:
            response = await self._http.post(
                WEBETU_BASE_URL + LOGIN_PATH,
                json={
                    "username": username,
                    "password": password,
                },
            )
        except httpx.TimeoutException as exc:
            raise WebEtuError("WebEtu authentication timed out") from exc
        except httpx.HTTPError as exc:
            raise WebEtuError("WebEtu authentication network failure") from exc
        payload = self._json(response, "authentication")
        data = payload.get("data", payload) if isinstance(payload, dict) else {}
        token = data.get("token") if isinstance(data, dict) else None
        uuid = data.get("uuid") if isinstance(data, dict) else None
        if response.status_code >= 400 or not token or not uuid:
            if isinstance(data, dict) and data.get("mfaEnable"):
                raise WebEtuError("WebEtu MFA requires manual completion in the app")
            raise WebEtuError("WebEtu rejected the configured credentials")
        self._webetu_token = str(token)
        self._uuid = str(uuid)
        await self._bootstrap_catering_identity()
        self._authenticated = True

    async def restaurants(self, *, refresh: bool = False) -> list[Restaurant]:
        if not self._authenticated:
            await self.authenticate()
            return list(self._restaurant_catalog.restaurants)
        if (not refresh and self._restaurant_catalog is not None
                and self._restaurant_catalog.student_id == self._uuid):
            return list(self._restaurant_catalog.restaurants)
        response = await self._request("GET", RESTAURANTS_PATH, params=self._identity())
        if response.status_code >= 400:
            raise WebEtuError("WebEtu restaurant retrieval failed")
        payload = self._json(response, "restaurant retrieval")
        try:
            catalog = RestaurantCatalog.from_response(str(self._uuid), payload)
        except ValueError as exc:
            raise WebEtuError(str(exc)) from exc
        self._restaurant_catalog = catalog
        return list(catalog.restaurants)

    async def eligible_dates(self) -> list[date]:
        if not self._authenticated:
            await self.authenticate()
        tomorrow = datetime.fromtimestamp(
            time.time() + self._server_clock_offset, ZoneInfo(self.settings.timezone)
        ).date() + timedelta(days=1)
        return [tomorrow + timedelta(days=offset) for offset in range(3)]

    async def reserve(self, meal: Meal, restaurant: Restaurant, dates: list[date]) -> ReservationResult:
        return await self.reserve_plan(meal, {day: restaurant for day in dates})

    async def reserve_plan(self, meal: Meal, restaurants: dict[date, Restaurant]) -> ReservationResult:
        async with self._reservation_lock:
            return await self._reserve_once(meal, dict(restaurants))

    async def _reserve_once(self, meal: Meal, restaurants: dict[date, Restaurant]) -> ReservationResult:
        dates = sorted(restaurants)
        if len(dates) != 3 or len(set(dates)) != 3:
            return ReservationResult(meal, False, False, "Exactly three eligible dates are required")
        if self.settings.dry_run:
            return ReservationResult(meal, True, True, "Dry-run: no request was submitted", True)
        if not self._authenticated:
            await self.authenticate()
        if dates != await self.eligible_dates():
            return ReservationResult(meal, False, False, "Dates are no longer eligible; start /reserve again")
        current = {item.id: item for item in await self.restaurants(refresh=True)}
        if any(r.id not in current or not current[r.id].supports(meal) for r in restaurants.values()):
            return ReservationResult(meal, False, False, "Restaurant is unavailable for this meal; start /reserve again")
        restaurants = {day: current[r.id] for day, r in restaurants.items()}
        meal_id = MEAL_TYPE_IDS[meal.value]
        history = await self.reservation_history()
        wanted = {d.isoformat() for d in dates}
        existing = [row for row in history
                    if str(row.get("date_reserve", ""))[:10] in wanted
                    and self._history_meal_id(row) == meal_id]
        if existing:
            if self._history_matches_plan(existing, meal_id, restaurants):
                return ReservationResult(meal, True, True, "Already reserved; verified in WebEtu history")
            return ReservationResult(meal, False, False,
                                     "Existing partial or different-restaurant reservations; review them in WebEtu before retrying")
        details = [json.dumps({
            "date_reserve": item.isoformat(),
            "menu_type": meal_id,
            "idDepot": self._numeric_id(restaurants[item].id),
        }, separators=(",", ":")) for item in dates]
        body = {**self._identity(), "details": details}

        # This is one request for one meal and three dates. The Telegram handler
        # invokes it independently for breakfast, lunch and dinner.
        try:
            response = await self._request("POST", RESERVE_PATH, json=body)
        except WebEtuError:
            # A timeout may occur after the server committed the operation.
            if self._authenticated and await self._verify_plan(meal_id, restaurants):
                return ReservationResult(meal, True, True, "Reservation verified after a network interruption")
            return ReservationResult(meal, False, False,
                                     "Submission outcome uncertain; check WebEtu history before retrying")
        payload = self._json(response, f"{meal.value} reservation")
        accepted = response.status_code in {200, 201}
        if isinstance(payload, str):
            accepted = accepted or payload == "Reserved"
        elif isinstance(payload, dict):
            data = payload.get("data")
            accepted = accepted or data == "Reserved" or (
                isinstance(data, dict) and data.get("status") == "success"
            )
        if not accepted:
            return ReservationResult(meal, False, False, self._failure_reason(payload))

        verified = await self._verify_plan(meal_id, restaurants)
        if verified:
            return ReservationResult(meal, True, True, "Successfully reserved and verified")
        return ReservationResult(meal, accepted, False, "Submission was not present in reservation history")

    async def close(self) -> None:
        await self._http.aclose()

    def _identity(self) -> dict[str, Any]:
        if not self._token or not self._uuid:
            raise WebEtuError("WebEtu session is not authenticated")
        if self._wilaya is None or self._residence is None:
            raise WebEtuError("WebEtu did not provide a catering wilaya and residence")
        return {
            "uuid": self._uuid,
            "wilaya": self._wilaya,
            "residence": self._residence,
            "token": self._token,
        }

    async def _bootstrap_catering_identity(self) -> None:
        """Reproduce WebEtu's read-only setup and ONOU token exchange."""
        if not self._uuid or not self._webetu_token:
            raise WebEtuError("WebEtu login did not provide a usable session")

        wilaya: Any = self.settings.webetu_wilaya
        residence: Any = self.settings.webetu_residence
        if not wilaya or not residence:
            year = self._data(await self._info_get(
                CURRENT_YEAR_PATH, "academic year retrieval"
            ))
            year_id = year.get("id") if isinstance(year, dict) else None
            if year_id is None:
                raise WebEtuError("WebEtu did not provide the current academic year")

            dia = self._data(await self._info_get(
                DIA_PATH_TEMPLATE.format(uuid=self._uuid, year_id=year_id),
                "DIA retrieval",
            ))
            dia_id = dia.get("id") if isinstance(dia, dict) else None
            if dia_id is None:
                raise WebEtuError("WebEtu did not provide the active student registration")

            housing = self._data(await self._info_get(
                HOUSING_PATH_TEMPLATE.format(uuid=self._uuid),
                "housing retrieval",
            ))
            if not isinstance(housing, list):
                raise WebEtuError("WebEtu returned invalid housing information")
            active_housing = next(
                (
                    row for row in housing
                    if isinstance(row, dict)
                    and str(row.get("idAnneeAcademique")) == str(year_id)
                ),
                None,
            )
            residence = active_housing.get("idResidance") if active_housing else None

            wilaya_data = self._data(await self._info_get(
                WILAYA_PATH_TEMPLATE.format(dia_id=dia_id),
                "registration wilaya retrieval",
            ))
            wilaya = wilaya_data.get("id") if isinstance(wilaya_data, dict) else wilaya_data

        if wilaya in (None, "") or residence in (None, ""):
            raise WebEtuError("No active WebEtu housing assignment is available for catering")

        identity = {
            "uuid": self._uuid,
            "wilaya": self._numeric_id(str(wilaya)),
            "residence": self._numeric_id(str(residence)),
            "token": self._webetu_token,
        }
        response = await self._safe_http_request(
            "POST",
            ONOU_BASE_URL + ONOU_LOGIN_PATH,
            operation="ONOU catering login",
            headers={"authorization": str(self._webetu_token)},
            json=identity,
        )
        payload = self._json(response, "ONOU catering login")
        data = self._data(payload)
        onou_token = data.get("token") if isinstance(data, dict) else None
        if response.status_code >= 400 or not onou_token:
            raise WebEtuError("WebEtu catering authentication failed")
        self._token = str(onou_token)
        self._wilaya = identity["wilaya"]
        self._residence = identity["residence"]

    async def _info_get(self, path: str, operation: str) -> Any:
        response = await self._safe_http_request(
            "GET",
            WEBETU_INFOS_BASE_URL + path,
            operation=operation,
            # WebEtu's shared Axios interceptor sends the stored token raw.
            # The separate ONOU client uses the Bearer scheme.
            headers={"authorization": str(self._webetu_token)},
        )
        if response.status_code in {401, 403}:
            raise WebEtuError("WebEtu session expired; run /login again")
        if response.status_code >= 400:
            raise WebEtuError(f"WebEtu failed during {operation}")
        return self._json(response, operation)

    async def _safe_http_request(
        self, method: str, url: str, *, operation: str, **kwargs: Any
    ) -> httpx.Response:
        if url.startswith(ONOU_BASE_URL + "/"):
            kwargs = self._signed_kwargs(kwargs)
        try:
            return await self._http.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise WebEtuError(f"WebEtu timed out during {operation}") from exc
        except httpx.HTTPError as exc:
            raise WebEtuError(f"WebEtu network failure during {operation}") from exc

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not self._authenticated:
            await self.authenticate()
        headers = dict(kwargs.pop("headers", {}))
        headers["authorization"] = f"Bearer {self._token}"
        kwargs = self._signed_kwargs({**kwargs, "headers": headers})
        try:
            response = await self._http.request(
                method, ONOU_BASE_URL + path, **kwargs
            )
        except httpx.TimeoutException as exc:
            raise WebEtuError(f"WebEtu {method} {path} timed out") from exc
        except httpx.HTTPError as exc:
            raise WebEtuError(f"WebEtu {method} {path} network failure") from exc
        if response.status_code in {401, 403}:
            self._clear_session()
            raise WebEtuError("WebEtu session expired; run /login again")
        return response

    def _signed_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        key = self.settings.onou_signing_key
        if not key:
            raise WebEtuError("WEBETU_ONOU_SIGNING_KEY is required for ONOU request signing")
        content, signature_headers = signed_request(
            key, kwargs.pop("json", None), unix_time=time.time() + self._server_clock_offset
        )
        kwargs["content"] = content
        kwargs["headers"] = {**kwargs.pop("headers", {}), **signature_headers}
        return kwargs

    async def _observe_server_clock(self, response: httpx.Response) -> None:
        # Only fresh authenticated service responses may calibrate our clock;
        # academic-year GETs can be cached and have an old Date header.
        trusted_hosts = {httpx.URL(WEBETU_BASE_URL).host, httpx.URL(ONOU_BASE_URL).host}
        if (response.request.url.scheme != "https"
                or response.request.url.host not in trusted_hosts
                or response.request.method != "POST"):
            return
        value = response.headers.get("date")
        if value:
            try:
                self._server_clock_offset = parsedate_to_datetime(value).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError):
                pass

    async def _verify(self, meal_id: int, restaurant: Restaurant, dates: list[date]) -> bool:
        rows = await self.reservation_history()
        return self._history_matches(rows, meal_id, restaurant, dates)

    async def _verify_plan(self, meal_id: int, restaurants: dict[date, Restaurant]) -> bool:
        return self._history_matches_plan(await self.reservation_history(), meal_id, restaurants)

    @classmethod
    def _history_matches_plan(cls, rows, meal_id, restaurants) -> bool:
        return all(cls._history_matches(rows, meal_id, restaurant, [day])
                   for day, restaurant in restaurants.items())

    async def reservation_history(self) -> list[dict[str, Any]]:
        rows = []
        for page in range(1, 101):
            response = await self._request("GET", HISTORY_PATH, params={**self._identity(), "page": page})
            if response.status_code >= 400:
                raise WebEtuError("Cannot check reservation history; submission stopped")
            payload = self._json(response, "reservation history")
            items = self._data(payload)
            if not isinstance(items, list) or not all(isinstance(row, dict) for row in items):
                raise WebEtuError("Invalid reservation history; submission stopped")
            rows.extend(items)
            meta = payload.get("meta", {}) if isinstance(payload, dict) else {}
            last_page = meta.get("last_page", 1) if isinstance(meta, dict) else 1
            if not isinstance(last_page, int) or last_page < 1 or last_page > 100:
                raise WebEtuError("Cannot fully check paginated reservation history")
            if page >= last_page:
                return rows
        raise WebEtuError("Cannot fully check reservation history")

    @staticmethod
    def _history_meal_id(row: dict[str, Any]) -> int | None:
        numeric = row.get("menu_type", row.get("mealId"))
        if str(numeric) in {"1", "2", "3"}:
            return int(numeric)
        label = str(row.get("mealtype_fr") or row.get("mealtype_ar") or "").casefold()
        if "petit" in label or "فطور" in label or "breakfast" in label:
            return 1
        if "déjeuner" in label or "dejeuner" in label or "غداء" in label:
            return 2
        if "dîner" in label or "diner" in label or "عشاء" in label:
            return 3
        return None

    @classmethod
    def _history_matches(cls, rows: list[dict[str, Any]], meal_id: int,
                         restaurant: Restaurant, dates: list[date]) -> bool:
        wanted_dates = {item.isoformat() for item in dates}
        found: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            row_date = str(row.get("date_reserve", ""))[:10]
            row_restaurant = row.get("idDepot", row.get("restoId"))
            row_meal = cls._history_meal_id(row)
            matches_restaurant = str(row_restaurant) == restaurant.id
            if row_restaurant is None:
                names = {restaurant.name, *restaurant.aliases}
                matches_restaurant = any(row.get(key) in names for key in ("depot_ar", "depot_fr"))
            if (row_date in wanted_dates and matches_restaurant
                    and str(row_meal) == str(meal_id)):
                found.add(row_date)
        return found == wanted_dates

    @staticmethod
    def _data(payload: Any) -> Any:
        return payload.get("data", payload) if isinstance(payload, dict) else payload

    @staticmethod
    def _json(response: httpx.Response, operation: str) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise WebEtuError(f"WebEtu returned a non-JSON response during {operation}") from exc

    @staticmethod
    def _numeric_id(value: str) -> int | str:
        try:
            return int(value)
        except (TypeError, ValueError):
            return value

    @staticmethod
    def _failure_reason(payload: Any) -> str:
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict):
                return str(data.get("message") or data.get("error") or "Reservation rejected")
            return str(payload.get("message") or payload.get("error") or data or "Reservation rejected")
        return str(payload or "Reservation rejected")

