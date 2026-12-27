"""Separate consumption from cash required to buy whole packs."""

from decimal import ROUND_CEILING
from decimal import Decimal as D

from .common import balance, cas


def line(item, grams, units):
    if "cas_number" in item:
        cas(item["cas_number"])
    pack = D(item.get("pack_grams", item["moq_grams"]))
    packs = (max(grams, item["moq_grams"]) / pack).to_integral_value(rounding=ROUND_CEILING)
    price = D(item["unit_price_cny_per_kg"]) / 1000
    return dict(
        **item,
        required_g=grams,
        order_g=packs * pack,
        excess_g=packs * pack - grams,
        purchase_cny=packs * pack * price,
        consumed_cny=grams * price,
        per_bottle_cny=grams * price / units,
    )


def cost(
    home,
    bottle_volume_ml,
    density_g_ml,
    production_units,
    concentration_percent,
    sourced_materials,
    solvent,
    waste_rate_percent=6,
    packaging_unit_cost_cny=None,
):
    balance(sourced_materials)
    units = production_units
    net = D(bottle_volume_ml) * density_g_ml * units
    gross = net * 100 / (100 - D(waste_rate_percent))
    oil = gross * concentration_percent / 100
    rows = [line(r, oil * r["parts_per_thousand"] / 1000, units) for r in sourced_materials]
    if gross > oil:
        rows.append(line(solvent, gross - oil, units))
    liquid = sum(r["consumed_cny"] for r in rows)
    cash = sum(r["purchase_cny"] for r in rows)
    pack = packaging_unit_cost_cny
    return {
        "basis": "scenario_only",
        "net_g": net,
        "gross_g": gross,
        "units": units,
        "lines": rows,
        "top3": [r["name"] for r in sorted(rows, key=lambda r: -r["consumed_cny"])[:3]],
        "liquid_per_bottle_cny": liquid / units,
        "packaging_per_bottle_cny": pack,
        "cogs_cny": None if pack is None else liquid / units + pack,
        "liquid_purchase_cny": cash,
        "purchase_cny": None if pack is None else cash + pack * units,
        "idle_cny": cash - liquid,
    }
