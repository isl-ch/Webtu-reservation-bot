"""WebEtu/ONOU contract verified from WebEtu 2.5.0 Hermes bytecode (HBC 96)."""

WEBETU_BASE_URL = "https://api-webetu.mesrs.dz"
WEBETU_INFOS_BASE_URL = WEBETU_BASE_URL + "/api/infos"
ONOU_BASE_URL = "https://gs-api.onou.dz/api"

LOGIN_PATH = "/api/authentication/v1/"
CURRENT_YEAR_PATH = "/AnneeAcademiqueEncours"
DIA_PATH_TEMPLATE = "/bac/{uuid}/anneeAcademique/{year_id}/dia"
HOUSING_PATH_TEMPLATE = "/bac/{uuid}/demandesHebregement"
WILAYA_PATH_TEMPLATE = "/wilayaInscription/{dia_id}"
ONOU_LOGIN_PATH = "/loginpwebetu"
RESTAURANTS_PATH = "/getdepotres"
RESERVE_PATH = "/reservemeal"
HISTORY_PATH = "/meal-reservations/student"

MEAL_TYPE_IDS = {
    "breakfast": 1,
    "lunch": 2,
    "dinner": 3,
}

CONTRACT_VERIFIED = True

