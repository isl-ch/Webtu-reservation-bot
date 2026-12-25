import asyncio
import json
from pathlib import Path

import httpx

from config import Settings
from webetu import Meal, Restaurant, WebEtuClient


def settings() -> Settings:
    return Settings("token", 1, Path(":memory:"), "Africa/Algiers",
                    "user", "pass", "16", "4", True,
                    "INFO", "test-signing-key")


def test_dry_run_is_three_independent_operations() -> None:
    async def run() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/authentication/v1/":
                return httpx.Response(200, json={"token": "webetu-token", "uuid": "student-uuid"})
            if request.url.path == "/api/loginpwebetu":
                return httpx.Response(200, json={"token": "onou-token"})
            if request.url.path == "/api/getdepotres":
                return httpx.Response(200, json={"depots": [{"id": 1, "nameAR": "مطعم"}]})
            return httpx.Response(404, json={"error": "unexpected test URL"})

        client = WebEtuClient(settings(), transport=httpx.MockTransport(handler))
        try:
            dates = await client.eligible_dates()
            assert len(dates) == 3
            assert (dates[1] - dates[0]).days == 1
            assert (dates[2] - dates[1]).days == 1
            results = [await client.reserve(meal, Restaurant("1", "R"), dates) for meal in Meal]
            assert len(results) == 3
            assert all(x.success and x.verified and x.dry_run for x in results)
            assert {x.meal for x in results} == set(Meal)
        finally:
            await client.close()
    asyncio.run(run())


def test_live_mode_sends_three_separate_meal_requests_and_verifies() -> None:
    async def run() -> None:
        submitted: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/authentication/v1/":
                return httpx.Response(200, json={"token": "secret-token", "uuid": "student-uuid"})
            if request.url.path == "/api/loginpwebetu":
                return httpx.Response(200, json={"token": "onou-token"})
            if request.url.path == "/api/getdepotres":
                return httpx.Response(200, json={"data": {"depots": [{"id": 9, "depot_ar": "مطعم"}]}})
            if request.url.path == "/api/reservemeal":
                body = json.loads(request.content)
                submitted.append(body)
                return httpx.Response(201, json={"status": "success"})
            if request.url.path == "/api/meal-reservations/student":
                details = [json.loads(item) for body in submitted for item in body["details"]]
                return httpx.Response(200, json={"data": details})
            return httpx.Response(404, json={"error": "unexpected test URL"})

        live = settings()
        object.__setattr__(live, "dry_run", False)
        client = WebEtuClient(live, transport=httpx.MockTransport(handler))
        try:
            await client.authenticate()
            restaurants = await client.restaurants()
            dates = await client.eligible_dates()
            results = [await client.reserve(meal, restaurants[0], dates) for meal in Meal]
        finally:
            await client.close()

        assert all(result.success and result.verified for result in results)
        assert len(submitted) == 3
        meal_ids = []
        for body in submitted:
            details = [json.loads(item) for item in body["details"]]
            assert len(details) == 3
            assert len({detail["menu_type"] for detail in details}) == 1
            assert [detail["date_reserve"] for detail in details] == [d.isoformat() for d in dates]
            meal_ids.append(details[0]["menu_type"])
        assert meal_ids == [1, 2, 3]

    asyncio.run(run())


def test_catering_identity_is_discovered_from_webetu() -> None:
    async def run() -> None:
        seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.url.path)
            if request.url.path == "/api/authentication/v1/":
                return httpx.Response(200, json={"token": "webetu-token", "uuid": "uuid-1"})
            if request.url.path != "/api/getdepotres":
                assert request.headers.get("authorization") == "webetu-token"
            if request.url.path == "/api/infos/AnneeAcademiqueEncours":
                return httpx.Response(200, json={"id": 2026})
            if request.url.path == "/api/infos/bac/uuid-1/anneeAcademique/2026/dia":
                return httpx.Response(200, json={"id": 77})
            if request.url.path == "/api/infos/bac/uuid-1/demandesHebregement":
                return httpx.Response(200, json=[
                    {"idAnneeAcademique": 2025, "idResidance": 2},
                    {"idAnneeAcademique": 2026, "idResidance": 4},
                ])
            if request.url.path == "/api/infos/wilayaInscription/77":
                return httpx.Response(200, json={"id": 16})
            if request.url.path == "/api/loginpwebetu":
                body = json.loads(request.content)
                assert body["wilaya"] == 16
                assert body["residence"] == 4
                return httpx.Response(200, json={"token": "onou-token"})
            if request.url.path == "/api/getdepotres":
                return httpx.Response(200, json={"depots": []})
            return httpx.Response(404, json={"error": "unexpected test URL"})

        discovered = settings()
        object.__setattr__(discovered, "webetu_wilaya", None)
        object.__setattr__(discovered, "webetu_residence", None)
        client = WebEtuClient(discovered, transport=httpx.MockTransport(handler))
        try:
            await client.authenticate()
            assert client.authenticated
        finally:
            await client.close()
        assert "/api/loginpwebetu" in seen

    asyncio.run(run())

