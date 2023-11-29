"""Carrier adapters. Only Northwind is live; Velo is wired up for the pilot."""

import os

import requests

NORTHWIND_URL = os.environ.get("NORTHWIND_API_URL", "https://api.northwind.example/v2")
NORTHWIND_KEY = os.environ.get("NORTHWIND_API_KEY", "")
TIMEOUT = 10


class CarrierError(Exception):
    pass


def buy_label(carrier: str, reference: str, ship_to: dict, weight_grams: int) -> dict:
    if carrier != "northwind":
        raise CarrierError(f"carrier {carrier} is not enabled")
    try:
        response = requests.post(
            f"{NORTHWIND_URL}/labels",
            json={"reference": reference, "ship_to": ship_to, "weight_grams": max(weight_grams, 100)},
            headers={"X-Carrier-Key": NORTHWIND_KEY},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise CarrierError(str(exc)) from exc
    body = response.json()
    return {"tracking_number": body["tracking_number"], "label_zpl": body["label_zpl"]}
