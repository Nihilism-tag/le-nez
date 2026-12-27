"""Only reviewed records can flow into a procurement estimate."""

import os
from datetime import date
from decimal import Decimal as D

from .common import cas, load, number
from .network import post


def current(row):
    return (
        isinstance(row.get("source"), str)
        and row["source"].strip()
        and date.fromisoformat(row["valid_until"]) >= date.today()
    )


def suppliers(
    home, material_name, cas_number, platforms, sourcing_stage, require_compliance_docs=False
):
    cas(cas_number)

    def match(row):
        return row["name"] == material_name and row["cas_number"] == cas_number

    def read(filename):
        return load(home / filename) if (home / filename).exists() else []

    quotes = read("quotes.json")
    floors = read("floors.json")
    gateway = os.getenv("LE_NEZ_QUOTE_URL")
    if gateway:
        payload = {
            "material_name": material_name,
            "cas_number": cas_number,
            "platforms": platforms,
            "sourcing_stage": sourcing_stage,
            "require_compliance_docs": require_compliance_docs,
        }
        quotes = quotes + post(gateway, payload, os.getenv("LE_NEZ_QUOTE_KEY", ""))["quotes"]
    offers = []
    rejected = []
    warnings = []
    required = {"COA", "SDS"} if require_compliance_docs else set()
    if sourcing_stage == "commercial_bulk":
        required.update(["COA", "SDS", "IFRA"])
    for row in quotes:
        if (
            not match(row)
            or row["platform"] not in platforms
            or row["sourcing_stage"] != sourcing_stage
        ):
            continue
        if row.get("reviewed") is not True or not current(row):
            warnings.append("unreviewed_or_expired")
            rejected.append(
                {
                    "name": row["name"],
                    "platform": row["platform"],
                    "warning": "unreviewed_or_expired",
                }
            )
            continue
        docs = row.get("docs", [])
        norm_docs = {"SDS" if d == "MSDS" else d for d in docs} if isinstance(docs, list) else set()
        if not isinstance(docs, list) or not required.issubset(norm_docs):
            warnings.append("missing_documents")
            rejected.append(
                {"name": row["name"], "platform": row["platform"], "warning": "missing_documents"}
            )
            continue
        price = number(row["unit_price_cny_per_kg"])
        dilution = number(row["dilution_percent"])
        if (
            not 0 < dilution <= 100
            or min(price, number(row["moq_grams"]), number(row["pack_grams"])) <= 0
        ):
            raise ValueError("invalid offer")
        refs = [
            number(r["cny_per_kg"])
            for r in floors
            if match(r) and number(r["dilution_percent"]) == dilution and current(r)
        ]
        if not refs or min(refs) <= 0:
            warnings.append("missing_reference_floor")
            rejected.append(
                {
                    "name": row["name"],
                    "platform": row["platform"],
                    "unit_price_cny_per_kg": price,
                    "warning": "missing_reference_floor",
                }
            )
        elif price < D("0.3") * max(refs):
            warnings.append("suspected_adulteration")
            rejected.append(
                {
                    "name": row["name"],
                    "platform": row["platform"],
                    "unit_price_cny_per_kg": price,
                    "warning": "suspected_adulteration",
                }
            )
        else:
            offers.append(row)
    return {
        "offers": offers,
        "rejected": rejected,
        "warnings": sorted(set(warnings)),
        "required_docs": sorted(required),
        "status": "candidates" if offers else "needs_verified_quote",
    }
