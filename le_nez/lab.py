from decimal import Decimal as D

from .common import balance


def scale(home, total_batch_grams, concentration_percent, ingredients):
    balance(ingredients)
    concentrate = D(total_batch_grams) * concentration_percent / 100
    lines = []
    for row in ingredients:
        stock = concentrate * row["parts_per_thousand"] / 1000
        active = stock * row["dilution_percent"] / 100
        lines.append(dict(**row, stock_g=stock, active_g=active, carrier_g=stock - active))
    active_total = sum(x["active_g"] for x in lines)
    return {
        "lines": lines,
        "concentrate_g": concentrate,
        "active_g": active_total,
        "carrier_g": concentrate - active_total,
        "solvent_g": total_batch_grams - concentrate,
    }
