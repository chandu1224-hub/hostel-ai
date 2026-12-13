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


def render_bed_dashboard(lang: str = "en") -> str:
    """Render a current-data bed dashboard as a Telegram-friendly PNG image."""
    import db

    beds = db.list_beds("all")
    total = len(beds)
    occupied = sum(1 for bed in beds if bed.get("status") == "occupied")
    vacant = sum(1 for bed in beds if bed.get("status") == "vacant")
    occupancy = round(occupied * 100 / total) if total else 0
    is_ta, is_hi = lang == "ta", lang == "hi"

    title = "படுக்கை நிலவர டாஷ்போர்டு" if is_ta else ("बिस्तर स्थिति डैशबोर्ड" if is_hi else "PG BED OCCUPANCY DASHBOARD")
    total_label = "மொத்த படுக்கைகள்" if is_ta else ("कुल बिस्तर" if is_hi else "TOTAL BEDS")
    occupied_label = "நிரம்பியது" if is_ta else ("भरे हुए" if is_hi else "OCCUPIED")
    vacant_label = "காலி" if is_ta else ("खाली" if is_hi else "VACANT")
    rate_label = "நிரப்பம்" if is_ta else ("भराव" if is_hi else "OCCUPANCY")
    room_label = "அறை" if is_ta else ("कमरा" if is_hi else "ROOM")
    tenant_label = "தங்கியிருப்பவர்" if is_ta else ("निवासी" if is_hi else "TENANT")

    width, margin, header_h = 1080, 32, 235
    cols, tile_w, tile_h, gap = 4, 246, 104, 14
    rows = max(1, math.ceil(max(total, 1) / cols))
    height = header_h + margin + rows * tile_h + (rows - 1) * gap + margin
    image = Image.new("RGB", (width, height), (242, 246, 252))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((18, 18, width-18, header_h-12), radius=28, fill=(22, 39, 78))
    draw.text((margin, 40), title, font=_font(34), fill="white")
    draw.text((margin, 105), f"{total_label}: {total}", font=_font(27), fill=(235, 241, 255))
    draw.text((margin+280, 105), f"{occupied_label}: {occupied}", font=_font(27), fill=(120, 240, 180))
    draw.text((margin+520, 105), f"{vacant_label}: {vacant}", font=_font(27), fill=(255, 205, 110))
    draw.text((margin, 165), f"{rate_label}: {occupancy}%", font=_font(28), fill=(130, 220, 255))

    if not beds:
        empty = "படுக்கைகள் பதிவு செய்யப்படவில்லை" if is_ta else ("अभी बिस्तर दर्ज नहीं हैं" if is_hi else "No beds have been registered yet.")
        draw.text((margin, header_h+margin), empty, font=_font(28), fill=(70, 80, 100))
    for index, bed in enumerate(beds):
        col, row = index % cols, index // cols
        x, y = margin + col * (tile_w + gap), header_h + margin + row * (tile_h + gap)
        is_vacant = bed.get("status") == "vacant"
        fill, outline = ((255, 245, 220), (225, 145, 30)) if is_vacant else ((222, 248, 235), (35, 160, 105))
        draw.rounded_rectangle((x, y, x+tile_w, y+tile_h), radius=16, fill=fill, outline=outline, width=3)
        label = str(bed.get("label") or "—")
        status = vacant_label if is_vacant else occupied_label
        draw.text((x+12, y+8), label, font=_font(23), fill=(25, 40, 65))
        draw.text((x+12, y+40), status, font=_font(19), fill=outline)
        detail = str(bed.get("tenant") or bed.get("room") or "")
        if detail:
            draw.text((x+12, y+68), detail[:20], font=_font(17), fill=(60, 70, 85))

    path = os.path.join(tempfile.gettempdir(), f"pg_bed_dashboard_{os.getpid()}_{abs(hash((tuple((b.get('label'), b.get('status'), b.get('tenant')) for b in beds), lang))) % 1000000}.png")
    image.save(path, "PNG", optimize=True)
    return path


def render_bed_report(lang: str = "en") -> str:
    """Render a detailed animated bed report; vacant tiles pulse gently."""
    import db

    beds = db.list_beds("all")
    total = len(beds)
    occupied = sum(1 for bed in beds if bed.get("status") == "occupied")
    vacant = sum(1 for bed in beds if bed.get("status") == "vacant")
    percent = round((occupied / total) * 100) if total else 0
    tamil = lang == "ta"
    title = "படுக்கை நிலவரம்" if tamil else "Bed Occupancy Overview"
    occupied_label = "நிரம்பியது" if tamil else "Occupied"
    vacant_label = "காலி" if tamil else "Vacant"
    total_label = "மொத்த படுக்கைகள்" if tamil else "Total beds"
    occupancy_label = "நிரப்பம்" if tamil else "Occupancy"

    cols, tile_w, tile_h, gap, margin = 5, 208, 108, 12, 28
    rows = max(1, math.ceil(total / cols))
    width = margin * 2 + cols * tile_w + (cols - 1) * gap
    header_h = 220
    height = header_h + margin + rows * tile_h + (rows - 1) * gap + margin
    font_title, font_metric, font_bed, font_detail = _font(34), _font(28), _font(25), _font(19)
    frames = []
    for frame_index in range(4):
        image = Image.new("RGB", (width, height), (245, 248, 252))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((14, 14, width-14, header_h-12), radius=28, fill=(22, 39, 78))
        draw.text((margin+8, 34), title, font=font_title, fill="white")
        summary = f"{total_label}: {total}     {occupied_label}: {occupied}     {vacant_label}: {vacant}"
        draw.text((margin+8, 92), summary, font=font_metric, fill=(240, 245, 255))
        draw.text((margin+8, 148), f"{occupancy_label}: {percent}%", font=font_metric, fill=(115, 240, 190))
        for index, bed in enumerate(beds):
            col, row = index % cols, index // cols
            x, y = margin + col * (tile_w + gap), header_h + margin + row * (tile_h + gap)
            is_vacant = bed.get("status") == "vacant"
            if is_vacant:
                pulse = (frame_index % 4) * 18
                fill, outline = (255, min(250, 232 + pulse), min(220, 176 + pulse)), (225, 145, 30)
            else:
                fill, outline = (222, 248, 235), (35, 160, 105)
            draw.rounded_rectangle((x, y, x+tile_w, y+tile_h), radius=18, fill=fill, outline=outline, width=3)
            draw.text((x+12, y+10), str(bed.get("label") or "—"), font=font_bed, fill=(25, 40, 65))
            draw.text((x+12, y+44), vacant_label if is_vacant else occupied_label, font=font_detail, fill=outline)
            detail = str(bed.get("tenant") or bed.get("room") or ("—" if not is_vacant else ""))
            if detail:
                draw.text((x+12, y+72), detail[:20], font=font_detail, fill=(60, 70, 85))
        frames.append(image)
    path = os.path.join(tempfile.gettempdir(), f"pg_bed_report_{os.getpid()}_{abs(hash((total, occupied, vacant, lang))) % 1000000}.gif")
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=350, loop=0, disposal=2)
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
