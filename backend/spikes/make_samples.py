"""Generate synthetic test inputs for B0 (no third-party menu photos needed, no copyright issues).

samples/menu_1_cafe_kcal.png      English café menu with declared kcal
samples/menu_2_south_indian.png   South Indian tiffin menu, ₹ prices, veg/non-veg marks, slight rotation + noise
samples/menu_3_bilingual.png      English + Devanagari menu (falls back to English if no Devanagari font)
samples/not_menu_receipt.png      A receipt, for the Classify check
"""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from _common import SAMPLES

FONT_CANDIDATES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf",
                   "C:/Windows/Fonts/arial.ttf"]
DEVANAGARI_CANDIDATES = ["/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
                         "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.ttf",
                         "C:/Windows/Fonts/Nirmala.ttf", "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc"]


def font(size: int, candidates=FONT_CANDIDATES):
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def page(title: str, sections: list[tuple[str, list[tuple[str, str, str]]]], path: Path,
         body_font=None, noisy: bool = False) -> None:
    img = Image.new("RGB", (1240, 1754), (250, 246, 238))
    d = ImageDraw.Draw(img)
    f_title, f_sec, f_item = font(64), font(40), body_font or font(32)
    d.text((80, 70), title, font=f_title, fill=(60, 30, 20))
    y = 190
    for sec, items in sections:
        d.text((80, y), sec, font=f_sec, fill=(150, 60, 30)); y += 64
        for name, price, extra in items:
            d.text((110, y), name, font=f_item, fill=(30, 30, 30))
            d.text((980, y), price, font=f_item, fill=(30, 30, 30))
            if extra:
                d.text((110, y + 38), extra, font=font(24), fill=(110, 110, 110)); y += 30
            y += 62
        y += 30
    if noisy:
        img = img.rotate(2.5, expand=True, fillcolor=(235, 230, 220)).filter(ImageFilter.GaussianBlur(0.8))
        px = img.load()
        rnd = random.Random(7)
        for _ in range(40000):
            x, yy = rnd.randrange(img.width), rnd.randrange(img.height)
            px[x, yy] = tuple(max(0, c - rnd.randrange(40)) for c in px[x, yy])
    img.save(path)


def main() -> list[Path]:
    out = []
    p = SAMPLES / "menu_1_cafe_kcal.png"
    page("Brew & Bite Café", [
        ("Coffee", [("Cappuccino (regular)", "₹220", "180 kcal"), ("Cold Brew", "₹240", "15 kcal"),
                    ("Hazelnut Latte", "₹260", "290 kcal")]),
        ("All-day plates", [("Teriyaki Noodles", "₹420", "610 kcal · contains soy"),
                            ("Grilled Paneer Bowl", "₹390", "520 kcal"),
                            ("Caesar Salad", "₹350", "410 kcal · contains egg")])], p)
    out.append(p)
    p = SAMPLES / "menu_2_south_indian.png"
    page("Sri Annapoorna Tiffins", [
        ("Tiffin (7am–11am)", [("(V) Idli Sambar (2 pcs)", "₹60", ""), ("(V) Masala Dosa", "₹90", ""),
                               ("(V) Pesarattu Upma", "₹110", ""), ("(V) Ven Pongal", "₹80", "")]),
        ("Meals", [("(V) South Indian Thali", "₹180", "rice, sambar, rasam, poriyal, curd"),
                   ("(NV) Chettinad Chicken Curry", "₹260", ""), ("(V) Bisi Bele Bath", "₹120", "")])], p, noisy=True)
    out.append(p)
    p = SAMPLES / "menu_3_bilingual.png"
    dev = font(32, DEVANAGARI_CANDIDATES)
    has_dev = getattr(dev, "path", "") and "Devanagari" in str(getattr(dev, "path", "")) or "Nirmala" in str(getattr(dev, "path", ""))
    items = ([("दाल तड़का / Dal Tadka", "₹180", ""), ("पनीर बटर मसाला / Paneer Butter Masala", "₹280", ""),
              ("जीरा राइस / Jeera Rice", "₹150", ""), ("तंदूरी रोटी / Tandoori Roti", "₹30", "")]
             if has_dev else
             [("Dal Tadka", "₹180", ""), ("Paneer Butter Masala", "₹280", ""), ("Jeera Rice", "₹150", ""),
              ("Tandoori Roti", "₹30", "")])
    page("Punjabi Rasoi", [("Main Course", items), ("Salads", [("Kachumber Salad", "₹90", "")])], p,
         body_font=dev if has_dev else None)
    out.append(p)
    p = SAMPLES / "not_menu_receipt.png"
    page("TAX INVOICE  #INV-20931", [("Billed items", [("Bill total", "₹1,284.00", "GSTIN 29ABCDE1234F1Z5"),
                                                         ("Paid via UPI", "", "Ref 638291")])], p)
    out.append(p)
    for x in out:
        print("wrote", x.relative_to(SAMPLES.parent))
    return out


if __name__ == "__main__":
    main()
