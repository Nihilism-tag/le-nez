"""Conservative screen. No CAS hit is never interpreted as clearance."""

from collections import defaultdict
from decimal import Decimal as D

from .common import load


def screen(home, ifra_category, concentration_percent, restricted_materials):
    path = home / "ifra.json"
    book = load(path) if path.exists() else {"source": None, "rules": []}
    category = ifra_category.split("_")[1]
    amounts = defaultdict(D)
    for row in restricted_materials:
        amounts[row["cas_or_name"]] += row["percent_in_oil"]
    if sum(amounts.values()) > 100:
        raise ValueError("sum of oil percentages >100")
    missing = set(amounts)
    checks = []
    for rule in book["rules"]:
        matches = sorted(set(rule["cas"]) & amounts.keys())
        if not matches:
            continue
        missing.difference_update(matches)
        percent = sum(amounts[c] for c in matches) * concentration_percent / 100
        kind = rule["type"]
        limit = rule["limits"].get(category)
        status = "manual_review"
        if "PROHIBITION" in kind or (limit is not None and percent > limit):
            status = "blocked"
        elif kind == "RESTRICTION" and limit is not None:
            status = "within_numeric_limit"
        checks.append(
            {
                "id": rule["id"],
                "materials": matches,
                "type": kind,
                "finished_percent": percent,
                "limit_percent": limit,
                "status": status,
            }
        )
    status = "unknown" if missing else "manual_review"
    if any(c["status"] == "blocked" for c in checks):
        status = "blocked"
    return {
        "category": category,
        "source": book["source"],
        "checks": checks,
        "unknown": sorted(missing),
        "status": status,
        "approved": False,
        "note": "仅作初筛。核对现行标准、规格、合并限制、天然来源贡献与批次文件；不可作为皮肤使用或销售许可。",
    }


def import_overview(path, home, source):
    """Extract only indexed restrictions. Preserve unknown conditions for manual review."""
    import hashlib
    import re

    from openpyxl import load_workbook

    from .common import dump

    book = load_workbook(path, read_only=True, data_only=True)
    result = {
        "source": {
            "label": source,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "reference": "https://ifrafragrance.org/standards-library",
        },
        "rules": [],
        "unindexed": [],
    }
    try:
        rows = book.active.values
        headers = next((r for r in rows if "CAS numbers" in r), ())
        categories = {c: f"Category {c} (%)" for c in ("4", "10A", "12")}
        if not {"Key", "IFRA Standard type", *categories.values()} <= set(headers):
            raise ValueError("unsupported IFRA overview columns")
        for row in rows:
            item = dict(zip(headers, row))
            key = str(item["Key"])
            if not key.startswith("IFRA_STD_"):
                continue
            ids = re.findall(r"(?<!\d)\d{2,7}-\d\d-\d(?!\d)", str(item["CAS numbers"]))
            if not ids:
                result["unindexed"].append(key)
                continue
            limits = {}
            for c, col in categories.items():
                text = str(item[col]).strip().replace(",", ".")
                if re.fullmatch(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", text):
                    limits[c] = D(text)
            result["rules"].append(
                {"id": key, "cas": ids, "type": str(item["IFRA Standard type"]), "limits": limits}
            )
    finally:
        book.close()
    if not result["rules"]:
        raise ValueError("empty IFRA import")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile("w", encoding="utf-8", dir=home, delete=False) as temp:
        temp.write(dump(result))
    home.joinpath(temp.name).replace(home / "ifra.json")
    return result
