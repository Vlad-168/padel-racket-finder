#!/usr/bin/env python3
"""Import padel rackets from PadelManija (padelmanija.rs) via the public WooCommerce Store API.

- data/catalog.json : rackets + shops. New rackets are ADDED with specs from the shop and
  DRAFT ratings computed from specs (our own heuristic, not the shop's ratings).
  Existing rackets are never overwritten, so Vlad's manual edits are safe.
- data/offers.json  : all PadelManija offers are REPLACED with fresh prices / stock / links.

- --images: downloads the first product photo for rackets without one into img/rackets/<id>.webp
  (white background trimmed, max 640 px tall) and sets image + imageCredit. Product photos belong to
  the shop/brand: keep imageCredit, and get PadelManija's permission (B2B). To drop them all, remove
  rackets' fields where imageCredit == "PadelManija" and delete the files.

Usage:  python3 scripts/import_padelmanija.py [--all] [--images]
        --all  also add out-of-stock models (default: only models in stock here or at another shop)
"""
import json
import re
import sys
import unicodedata
import urllib.request
from datetime import date
from pathlib import Path

API = "https://padelmanija.rs/wp-json/wc/store/v1"
SHOP_ID = "padelmanija"
ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "data" / "catalog.json"
OFFERS = ROOT / "data" / "offers.json"
UA = {"User-Agent": "padel-racket-finder/0.1 (price import)"}


def get(path):
    req = urllib.request.Request(API + path, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def slugify(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def split_name(name):
    """'Nox AT10 Genius 18K Alum 2026 by Agustín Tapia' -> ('Nox', 'AT10 Genius 18K Alum', 2026)."""
    name = re.sub(r"\(.*?\)", "", name).strip()
    m = re.search(r"\b(20\d\d)\b", name)
    year = int(m.group(1)) if m else None
    base = name[: m.start()].strip() if m else re.sub(r"\s+by\s+.*$", "", name).strip()
    brand, _, model = base.partition(" ")
    return brand, model.strip(), year


def attrs(p):
    return {a["name"]: [t["name"] for t in a["terms"]] for a in p.get("attributes", [])}


SHAPE = {"Okrugli": "round", "Suza": "teardrop", "Hibridni": "teardrop", "Dijamant": "diamond", "Geometrijski": "diamond"}
BALANCE = {"Nizak": "low", "Srednji": "medium", "Visok": "high"}
DEFAULT_BALANCE = {"round": "low", "teardrop": "medium", "diamond": "high"}
# "Dodir" (feel) -> our 3-level core. Medium-firm counts as medium; only "Čvrst" is hard.
CORE = {"Mek": "soft", "Srednje-Mek": "soft", "Srednje": "medium", "Srednje-Čvrst": "medium", "Čvrst": "hard"}


def weight_range(s):
    nums = [int(n) for n in re.findall(r"\d{3}", s or "")]
    if not nums:
        return [355, 370]
    return [min(nums), max(nums)] if len(nums) > 1 else [nums[0] - 5, nums[0] + 5]


def clamp(v):
    return max(1, min(10, round(v)))


def draft_ratings(shape, balance, core, feel, surface, w, price):
    """Own heuristic from specs. DRAFT — Vlad calibrates by hand.
    Ratings are a trade-off profile: their sum is ~fixed, a bit higher for carbon / premium models."""
    base = {
        "round":    dict(power=5, control=8, maneuver=7, comfort=7, sweetSpot=8),
        "teardrop": dict(power=7, control=7, maneuver=7, comfort=6, sweetSpot=6),
        "diamond":  dict(power=8.5, control=5.5, maneuver=5.5, comfort=5, sweetSpot=4.5),
    }[shape].copy()
    if balance == "low":
        base["power"] -= .5; base["control"] += .5; base["maneuver"] += .5; base["sweetSpot"] += .5
    if balance == "high":
        base["power"] += .5; base["control"] -= .5; base["maneuver"] -= .5
    fe = {"Mek": 2, "Srednje-Mek": 1, "Srednje": 0, "Srednje-Čvrst": -1, "Čvrst": -2}.get(feel, 0)
    base["comfort"] += fe
    base["sweetSpot"] += fe * .25
    base["power"] -= fe * .25
    s = (surface or "").lower()
    if "glass" in s or "fibrix" in s or "comfort" in s:
        base["comfort"] += .5; base["power"] -= .5
    if re.search(r"(12|15|16|18|24)k", s):
        base["power"] += .5; base["comfort"] -= .5
    avg = (w[0] + w[1]) / 2
    if avg >= 368:
        base["power"] += .5; base["maneuver"] -= 1
    if avg <= 357:
        base["maneuver"] += 1; base["power"] -= .5
    quality = 0
    if re.search(r"carbon|karbon", s):
        quality += 1
    if re.search(r"(12|15|16|18|24)k", s):
        quality += 1
    if price >= 30000:
        quality += 1
    target = 31 + quality
    total = sum(base.values())
    return {k: clamp(v * target / total) for k, v in base.items()}


def min_level(levels, shape, feel):
    if any("Početn" in l for l in levels):
        return 1
    if shape == "diamond":
        return 4 if feel == "Čvrst" else 3
    return 2


TXT = {
    "ru": {
        "shape": {"round": "Круглая форма", "teardrop": "Форма «капля»", "diamond": "Диамант"},
        "hybrid": "Гибридная форма", "geo": "Геометрическая форма",
        "bal": {"low": "низкий баланс", "medium": "средний баланс", "high": "высокий баланс"},
        "core": {"soft": "мягкое ядро", "medium": "ядро средней жёсткости", "hard": "жёсткое ядро"},
        "surface": "покрытие",
        "hint": {
            "round": "Прощает ошибки и помогает держать мяч в игре.",
            "teardrop": "Баланс мощи и контроля — подходит большинству стилей.",
            "diamond": "Для атаки и завершения сверху, требует уверенной техники.",
        },
        "soft": "Мягкое ядро бережёт руку.", "hard": "Жёсткое ядро — для быстрой руки.", "light": "Лёгкая — быстрая у сетки.",
    },
    "sr": {
        "shape": {"round": "Okrugli oblik", "teardrop": "Oblik kapi", "diamond": "Dijamant"},
        "hybrid": "Hibridni oblik", "geo": "Geometrijski oblik",
        "bal": {"low": "nizak balans", "medium": "srednji balans", "high": "visok balans"},
        "core": {"soft": "meko jezgro", "medium": "jezgro srednje tvrdoće", "hard": "tvrdo jezgro"},
        "surface": "površina",
        "hint": {
            "round": "Oprašta greške i pomaže da lopta ostane u igri.",
            "teardrop": "Balans snage i kontrole — odgovara većini stilova.",
            "diamond": "Za napad i završnicu odozgo, traži sigurnu tehniku.",
        },
        "soft": "Meko jezgro štedi ruku.", "hard": "Tvrdo jezgro — za brzu ruku.", "light": "Lakši — brz na mreži.",
    },
}


def why(lang, raw_shape, shape, balance, core, core_name, surface, w):
    t = TXT[lang]
    sh = t["hybrid"] if raw_shape == "Hibridni" else t["geo"] if raw_shape == "Geometrijski" else t["shape"][shape]
    parts = [sh, t["bal"][balance], f'{t["core"][core]} ({core_name})' if core_name else t["core"][core]]
    if surface:
        parts.append(f'{t["surface"]} {surface}')
    s = ", ".join(parts) + ". " + t["hint"][shape]
    if core == "soft":
        s += " " + t["soft"]
    if core == "hard":
        s += " " + t["hard"]
    if (w[0] + w[1]) / 2 <= 357:
        s += " " + t["light"]
    return s


IMG_DIR = ROOT / "img" / "rackets"


def save_photo(url, rid):
    """Download, trim white margins, resize, save as WebP. Returns the site-relative path."""
    import io
    from PIL import Image, ImageChops  # pip install pillow
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        im = Image.open(io.BytesIO(r.read())).convert("RGB")
    bg = Image.new("RGB", im.size, (255, 255, 255))
    box = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
    if box:
        im = im.crop(box)
    if im.height > 640:
        im = im.resize((round(im.width * 640 / im.height), 640), Image.LANCZOS)
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    im.save(IMG_DIR / f"{rid}.webp", "WEBP", quality=82, method=6)
    return f"img/rackets/{rid}.webp"


def main():
    add_all = "--all" in sys.argv
    images = "--images" in sys.argv
    today = date.today().isoformat()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    offers = json.loads(OFFERS.read_text(encoding="utf-8"))
    known = {r["id"] for r in catalog["rackets"]}
    # in stock at another shop (e.g. eponuda.com) -> worth adding even if PadelManija is out of stock
    elsewhere = {o["racketId"] for o in offers["offers"] if o["inStock"] and o["shopId"] != SHOP_ID}

    cat = next(c for c in get("/products/categories") if c["slug"] == "reketi-za-padel")
    products, page = [], 1
    while True:
        batch = get(f"/products?category={cat['id']}&per_page=100&page={page}")
        products += batch
        if len(batch) < 100:
            break
        page += 1

    new_offers, added = [], 0
    for p in products:
        a = attrs(p)
        levels = a.get("Nivo igre", [])
        if any("Junior" in l or "Deč" in l for l in levels) or "dečiji" in p["name"].lower():
            continue
        brand, model, year = split_name(p["name"])
        rid = slugify(f"{brand} {model} {year or ''}")
        raw_shape = (a.get("Oblik") or ["Suza"])[0]
        shape = SHAPE.get(raw_shape, "teardrop")
        balance = BALANCE.get((a.get("Balans") or [""])[0], DEFAULT_BALANCE[shape])
        feel = (a.get("Dodir") or ["Srednje"])[0]
        core = CORE.get(feel, "medium")
        core_name = (a.get("Jezgro") or [""])[0]
        surface = (a.get("Lice") or [""])[0]
        w = weight_range((a.get("Težina") or [""])[0])
        price = int(p["prices"]["price"]) // 10 ** p["prices"]["currency_minor_unit"]

        if rid not in known and (p["is_in_stock"] or rid in elsewhere or add_all):
            catalog["rackets"].append({
                "id": rid, "brand": brand, "model": model, "year": year,
                "shape": shape, "balance": balance, "weightG": w, "core": core, "surface": surface,
                "ratings": draft_ratings(shape, balance, core, feel, surface, w, price),
                "minLevel": min_level(levels, shape, feel),
                "why": {l: why(l, raw_shape, shape, balance, core, core_name, surface, w) for l in ("ru", "sr")},
                **({"forWomen": True} if re.search(r"\b(Woman|W|Girl)\b", model) else {}),
                "draft": True, "source": SHOP_ID,
            })
            known.add(rid)
            added += 1
        if images and rid in known and p.get("images"):
            racket = next(r for r in catalog["rackets"] if r["id"] == rid)
            if not racket.get("image"):
                try:
                    racket["image"] = save_photo(p["images"][0]["src"], rid)
                    racket["imageCredit"] = "PadelManija"
                except Exception as e:  # keep going; the site shows a silhouette instead
                    print("photo failed:", rid, e)
        if rid in known:
            new_offers.append({"racketId": rid, "shopId": SHOP_ID, "priceRsd": price,
                               "inStock": bool(p["is_in_stock"]), "url": p["permalink"], "checkedAt": today})

    offers["offers"] = [o for o in offers["offers"] if o["shopId"] != SHOP_ID] + new_offers
    offers["updatedAt"] = today
    CATALOG.write_text(json.dumps(catalog, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    OFFERS.write_text(json.dumps(offers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    in_stock = sum(o["inStock"] for o in new_offers)
    print(f"products: {len(products)}, rackets added: {added}, catalog size: {len(catalog['rackets'])}, "
          f"padelmanija offers: {len(new_offers)} ({in_stock} in stock)")


if __name__ == "__main__":
    main()
