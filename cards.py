"""Locally rendered Telegram response cards and tiny original status GIFs.

Rendering is optional at runtime: callers should fall back to plain text on errors.
"""
from __future__ import annotations

import os
import tempfile
import math
from PIL import Image, ImageDraw, ImageFont

W, H = 960, 540
BG = (247, 249, 252)
INK = (27, 39, 56)
ACCENT = (43, 105, 190)


def _font(size: int):
    candidates = [
        os.path.join(os.path.dirname(__file__), "fonts", "NotoSansTamil-Regular.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.RAQM)
            except Exception:
                continue
    return ImageFont.load_default()


def classify(text: str) -> str:
    low = (text or "").lower()
    if any(x in low for x in ("vacant", "காலி படுக்க", "காலி:", "vacancy")):
        return "vacant"
    if any(x in low for x in ("overdue", "pending", "rent due", "நிலுவை", "பணம் செலுத்த")):
        return "dues"
    if any(x in low for x in ("payment recorded", "payment saved", "paid", "பணம் பதிவு", "செலுத்தப்பட்டது")):
        return "payment"
    if any(x in low for x in ("vacating", "move out", "வெளியேற", "காலி செய்ப")):
        return "moveouts"
    if any(x in low for x in ("tenant", "வாடகையாளர்", "தங்கியிருப்ப")):
        return "tenant"
    if any(x in low for x in ("error", "couldn't", "failed", "முடியவில்லை", "⚠️")):
        return "error"
    return "general"


def _wrap(draw, text, font, max_width):
    lines, current = [], ""
    for word in text.split():
        candidate = (current + " " + word).strip()
        if current and draw.textbbox((0, 0), candidate, font=font)[2] > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def render_card(text: str, category: str | None = None) -> str:
    category = category or classify(text)
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 24, W-24, H-24), radius=30, fill="white", outline=(225, 231, 240), width=2)
    color = (190, 65, 65) if category == "error" else ACCENT
    draw.rounded_rectangle((24, 24, W-24, 122), radius=28, fill=color)
    titles = {
        "vacant": "Vacant Beds  |  காலி படுக்கைகள்",
        "tenant": "Tenant Details  |  வாடகையாளர்",
        "dues": "Rent Due  |  நிலுவை வாடகை",
        "payment": "Payment Saved  |  பணம் பதிவு",
        "moveouts": "Move-outs  |  வெளியேறுபவர்கள்",
        "error": "Please Check  |  சரிபார்க்கவும்",
        "general": "PG Manager AI",
    }
    draw.text((58, 54), titles.get(category, titles["general"]), font=_font(32), fill="white")
    body_font = _font(29)
    y, max_width = 155, W-120
    for para in (text or "—").splitlines():
        if not para.strip():
            y += 14
            continue
        for line in _wrap(draw, para, body_font, max_width):
            draw.text((60, y), line, font=body_font, fill=INK)
            y += 42
            if y > H-75:
                draw.text((60, H-75), "…", font=body_font, fill=INK)
                break
        if y > H-75:
            break
    draw.text((60, H-58), "PG Manager AI  •  Owner dashboard assistant", font=_font(18), fill=(105, 116, 132))
    path = os.path.join(tempfile.gettempdir(), f"pg_card_{os.getpid()}_{abs(hash(text))%1000000}.png")
    image.save(path, "PNG")
    return path


def render_sticker(kind: str = "success") -> str:
    """Create an original small animated GIF for success/wait/error states."""
    colors = {"success": (44, 170, 105), "wait": (55, 125, 205), "error": (205, 70, 70)}
    color = colors.get(kind, colors["success"])
    frames = []
    for i in range(8):
        frame = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        d = ImageDraw.Draw(frame)
        pulse = int(8 * math.sin(i * math.pi / 4))
        d.ellipse((36-pulse, 36-pulse, 220+pulse, 220+pulse), fill=color)
        if kind == "success":
            d.line((75, 132, 112, 168, 180, 90), fill="white", width=18)
        elif kind == "error":
            d.line((88, 88, 168, 168), fill="white", width=18)
            d.line((168, 88, 88, 168), fill="white", width=18)
        else:
            d.arc((76, 76, 180, 180), start=i*45, end=i*45+260, fill="white", width=14)
        frames.append(frame)
    path = os.path.join(tempfile.gettempdir(), f"pg_sticker_{kind}.gif")
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0, disposal=2, transparency=0)
    return path
