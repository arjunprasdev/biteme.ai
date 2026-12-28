"""Three synthetic, photo-like menu images with ground truth, for the Document AI Extract and Gemma 4 spikes.

  cd backend && python -m spikes.fixtures.make_menus     # writes spikes/out/menus/*.png|jpg + expected.json

Real menu photos are better evidence: pass them to the spikes with --images. Needs Pillow (spikes/requirements.txt).
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from spikes._common import OUT, SpikeError

MENU_DIR = OUT / "menus"

# (section, name, price, kcal or None, veg_flag, description or None)
MENUS: dict[str, dict[str, Any]] = {
    "udupi_grand.png": {
        "title": "UDUPI GRAND", "subtitle": "Pure Vegetarian · Tiffin & Meals", "currency": "INR", "price_fmt": "Rs. {:.0f}",
        "columns": 1, "style": "clean", "items": [
            ("Tiffin (7 am - 11 am)", "Idli (2 pcs)", 60, None, "veg", None),
            ("Tiffin (7 am - 11 am)", "Masala Dosa", 110, None, "veg", None),
            ("Tiffin (7 am - 11 am)", "Rava Idli", 80, None, "veg", None),
            ("Tiffin (7 am - 11 am)", "Medu Vada (2 pcs)", 70, None, "veg", None),
            ("Tiffin (7 am - 11 am)", "Ven Pongal", 90, None, "veg", None),
            ("Meals", "South Indian Thali", 220, None, "veg", None),
            ("Meals", "Bisi Bele Bath", 140, None, "veg", None),
            ("Meals", "Curd Rice", 120, None, "veg", None),
            ("Beverages", "Filter Coffee", 40, None, "veg", None),
            ("Beverages", "Masala Chai", 35, None, "veg", None),
            ("Beverages", "Fresh Lime Soda", 60, None, "veg", None),
        ]},
    "spice_route.jpg": {
        "title": "SPICE ROUTE", "subtitle": "North Indian Kitchen · prices in INR", "currency": "INR", "price_fmt": "{:.0f}",
        "columns": 2, "style": "photo", "items": [
            ("Starters", "Paneer Tikka", 320, 410, "veg", None),
            ("Starters", "Chicken Tikka", 380, 360, "nonveg", None),
            ("Starters", "Hara Bhara Kebab", 260, 290, "veg", None),
            ("Starters", "Egg Bhurji", 180, None, "egg", None),
            ("Main Course", "Dal Makhani", 280, 450, "veg", None),
            ("Main Course", "Butter Chicken", 420, 620, "nonveg", None),
            ("Main Course", "Palak Paneer", 300, 390, "veg", None),
            ("Main Course", "Rajma Masala", 260, None, "veg", None),
            ("Breads & Rice", "Tandoori Roti", 40, 120, "veg", None),
            ("Breads & Rice", "Butter Naan", 70, 260, "veg", None),
            ("Breads & Rice", "Jeera Rice", 180, 330, "veg", None),
            ("Breads & Rice", "Veg Biryani", 290, 520, "veg", None),
        ]},
    "bean_and_brew.png": {
        "title": "Bean & Brew Cafe", "subtitle": "All day breakfast · bowls · sandwiches", "currency": "USD",
        "price_fmt": "${:.2f}", "columns": 1, "style": "skewed", "items": [
            ("Breakfast", "Avocado Toast", 9.50, None, "veg", "Sourdough, smashed avocado, chilli flakes"),
            ("Breakfast", "Greek Yogurt Bowl", 7.25, None, "veg", "Honey, granola, mixed berries"),
            ("Bowls & Salads", "Quinoa Power Bowl", 12.00, None, "veg", "Quinoa, chickpeas, roasted veg, tahini"),
            ("Bowls & Salads", "Chicken Caesar Salad", 10.50, None, "nonveg", "Romaine, parmesan, croutons"),
            ("Pasta & Sandwiches", "Penne Arrabbiata", 13.00, None, "veg", "Spicy tomato sauce, basil"),
            ("Pasta & Sandwiches", "Grilled Chicken Sandwich", 11.75, None, "nonveg", "Whole wheat, pesto mayo"),
            ("Drinks", "Cold Brew", 4.50, None, "veg", None),
            ("Drinks", "Iced Matcha Latte", 5.25, None, "veg", None),
        ]},
}
FONT_FILES = {
    False: ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"],
    True: ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"],
}
VEG_COLOURS = {"veg": (34, 139, 34), "nonveg": (178, 34, 34), "egg": (218, 165, 32)}


def expected() -> dict[str, list[dict[str, Any]]]:
    return {name: [{"section": s, "name": n, "price": p, "currency": m["currency"], "declared_kcal": k,
                    "veg_flag": v, "description": d} for s, n, p, k, v, d in m["items"]]
            for name, m in MENUS.items()}


def ensure_menus(out_dir: Path = MENU_DIR) -> list[Path]:
    paths = [out_dir / name for name in MENUS]
    if all(p.exists() for p in paths):
        return paths
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
    except ImportError as exc:
        raise SpikeError("Pillow is needed to draw the synthetic menus (pip install -r spikes/requirements.txt), "
                         "or pass real photos with --images") from exc

    def font(size: int, bold: bool = False) -> Any:
        for path in FONT_FILES[bold]:
            if Path(path).exists():
                return ImageFont.truetype(path, size)
        try:
            return ImageFont.load_default(size=size)
        except TypeError:  # Pillow < 10.1
            return ImageFont.load_default()

    rng = random.Random(7)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, menu in MENUS.items():
        width, height = (1600, 1500) if menu["columns"] == 2 else (1100, 1600)
        bg = (250, 244, 230) if menu["style"] == "skewed" else (255, 253, 248)
        img = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(img)
        draw.text((width // 2, 70), menu["title"], font=font(64, True), fill=(60, 30, 20), anchor="mm")
        draw.text((width // 2, 135), menu["subtitle"], font=font(28), fill=(110, 80, 60), anchor="mm")
        sections: dict[str, list[tuple]] = {}
        for item in menu["items"]:
            sections.setdefault(item[0], []).append(item)
        col_w = width // menu["columns"]
        col, y = 0, 210
        per_col = -(-len(sections) // menu["columns"])
        for i, (section, items) in enumerate(sections.items()):
            if menu["columns"] == 2 and i == per_col:
                col, y = 1, 210
            x0, x1 = col * col_w + 60, (col + 1) * col_w - 60
            draw.text((x0, y), section.upper(), font=font(34, True), fill=(150, 60, 30))
            y += 58
            for _, dish, price, kcal, veg, desc in items:
                draw.rectangle((x0, y + 6, x0 + 22, y + 28), outline=VEG_COLOURS[veg], width=3)
                draw.ellipse((x0 + 6, y + 12, x0 + 16, y + 22), fill=VEG_COLOURS[veg])
                draw.text((x0 + 36, y), dish, font=font(30), fill=(30, 30, 30))
                draw.text((x1, y), menu["price_fmt"].format(price), font=font(30, True), fill=(30, 30, 30), anchor="ra")
                y += 40
                if kcal:
                    draw.text((x0 + 36, y - 4), f"{kcal} kcal", font=font(22), fill=(90, 90, 90))
                    y += 28
                if desc:
                    draw.text((x0 + 36, y - 4), desc, font=font(22), fill=(100, 90, 80))
                    y += 30
                y += 10
            y += 24
        if menu["style"] == "photo":
            img = img.rotate(2.5, resample=Image.BICUBIC, expand=True, fillcolor=(70, 60, 50))
            img = img.filter(ImageFilter.GaussianBlur(0.9))
            px = img.load()
            for _ in range(img.width * img.height // 25):
                x, y2 = rng.randrange(img.width), rng.randrange(img.height)
                r, g, b = px[x, y2]
                d = rng.randint(-28, 28)
                px[x, y2] = (max(0, min(255, r + d)), max(0, min(255, g + d)), max(0, min(255, b + d)))
        elif menu["style"] == "skewed":
            img = img.transform(img.size, Image.AFFINE, (1, 0.05, -40, 0.015, 1, -10), resample=Image.BICUBIC,
                                fillcolor=(200, 190, 175))
        save_kw = {"quality": 70} if name.endswith(".jpg") else {}
        img.save(out_dir / name, **save_kw)
    (out_dir / "expected.json").write_text(json.dumps(expected(), indent=1), encoding="utf-8")
    return paths


if __name__ == "__main__":
    for p in ensure_menus():
        print(p)
