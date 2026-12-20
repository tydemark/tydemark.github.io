"""Line icons for categories and page sections. 24 by 24, drawn with the current text colour."""
from __future__ import annotations

import re

P = {
    "plane": '<path transform="rotate(45 12 12)" d="M12 2.5c.9 0 1.5.8 1.5 2v5l7 4.5v2l-7-2.2v4.2l2 1.5v1.5l-3.5-1-3.5 1v-1.5l2-1.5v-4.2l-7 2.2v-2l7-4.5v-5c0-1.2.6-2 1.5-2z"/>',
    "shirt": '<path d="M8.5 3.5 3 6.5l2 4.5 2.5-1V20.5h9V10l2.5 1 2-4.5-5.5-3c-.6 1.6-2 2.5-3.5 2.5S9.1 5.1 8.5 3.5z"/>',
    "lipstick": '<path d="M8.5 20.5h7V12h-7z"/><path d="M10 12V7.5l4-3V12"/><path d="M8.5 15.5h7"/>',
    "sparkle": '<path d="M11 3.5 12.6 8.4 17.5 10 12.6 11.6 11 16.5 9.4 11.6 4.5 10 9.4 8.4z"/><path d="M18 15v5"/><path d="M15.5 17.5h5"/>',
    "home": '<path d="M3.5 11 12 4l8.5 7"/><path d="M5.5 9.5v11h13v-11"/><path d="M10 20.5V15h4v5.5"/>',
    "sofa": '<path d="M5 11V8.5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2V11"/><path d="M3 12.5a1.5 1.5 0 0 1 3 0V15h12v-2.5a1.5 1.5 0 0 1 3 0v5.5H3z"/><path d="M5 18v2"/><path d="M19 18v2"/>',
    "wrench": '<path d="M15 3.8a4.5 4.5 0 0 0-5.3 6L3.8 15.7a1.8 1.8 0 0 0 0 2.5l2 2a1.8 1.8 0 0 0 2.5 0l5.9-5.9a4.5 4.5 0 0 0 6-5.3l-3 3-2.7-.5-.5-2.7z"/>',
    "heart": '<path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.3 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z"/>',
    "laptop": '<rect x="5" y="5" width="14" height="10" rx="1.5"/><path d="M2.5 19h19"/><path d="M4 15l-1.5 4h19L20 15"/>',
    "plug": '<path d="M9 3v5"/><path d="M15 3v5"/><path d="M6.5 8h11v3a5.5 5.5 0 0 1-11 0z"/><path d="M12 16.5V21"/>',
    "pulse": '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
    "clipboard": '<rect x="5" y="4.5" width="14" height="16" rx="2"/><path d="M9 4.5V3h6v1.5"/><path d="M8.5 10h7"/><path d="M8.5 13.5h7"/><path d="M8.5 17h4"/>',
    "bag": '<path d="M5 8h14l-1 12.5H6z"/><path d="M9 10V7a3 3 0 0 1 6 0v3"/>',
    "ticket": '<path d="M3.5 8V6.5h17V8a2.5 2.5 0 0 0 0 5v4.5h-17V13a2.5 2.5 0 0 0 0-5z"/><path d="M14.5 6.5v11" stroke-dasharray="2 2"/>',
    "dumbbell": '<path d="M7 12h10"/><rect x="3.5" y="8" width="3.5" height="8" rx="1"/><rect x="17" y="8" width="3.5" height="8" rx="1"/><path d="M2 12h1.5"/><path d="M20.5 12H22"/>',
    "phone": '<rect x="7" y="3" width="10" height="18" rx="2"/><path d="M11 17.5h2"/>',
    "cap": '<path d="M2.5 9.5 12 5l9.5 4.5L12 14z"/><path d="M6.5 11.5v4.5c1.5 1.3 3.5 2 5.5 2s4-.7 5.5-2v-4.5"/><path d="M21.5 9.5v5"/>',
    "trend": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "bank": '<path d="M3 9.5 12 4l9 5.5"/><path d="M4 20.5h16"/><path d="M6 11v7"/><path d="M10 11v7"/><path d="M14 11v7"/><path d="M18 11v7"/>',
    "shield": '<path d="M12 3.5 19 6v5.5c0 4.5-3 7.6-7 9-4-1.4-7-4.5-7-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "paw": '<circle cx="7" cy="9.5" r="1.8"/><circle cx="10.5" cy="6" r="1.8"/><circle cx="14.5" cy="6" r="1.8"/><circle cx="18" cy="9.5" r="1.8"/><path d="M12.5 11c-2.8 0-5.5 3.8-5.5 6.2 0 1.8 1.6 2.8 3.2 2.3a7.4 7.4 0 0 1 4.6 0c1.6.5 3.2-.5 3.2-2.3 0-2.4-2.7-6.2-5.5-6.2z"/>',
    "baby": '<circle cx="12" cy="12" r="8.5"/><path d="M9 14c.8 1 1.8 1.5 3 1.5s2.2-.5 3-1.5"/><path d="M9.5 10h0"/><path d="M14.5 10h0"/><path d="M12 3.5c-1.5 0-2 1.5-1 2.5"/>',
    "car": '<path d="M4 16.5V12l2-5h12l2 5v4.5z"/><path d="M4 12h16"/><path d="M6 16.5V19"/><path d="M18 16.5V19"/><path d="M7.5 14.3h0"/><path d="M16.5 14.3h0"/>',
    "scooter": '<circle cx="6" cy="17.5" r="2.5"/><circle cx="18" cy="17.5" r="2.5"/><path d="M8.5 17.5h7l2-8h2.5"/><path d="M3 11.5h6l1.5 6"/>',
    "basket": '<path d="M3 10h18l-2 10.5H5z"/><path d="M8 10l3-6"/><path d="M16 10l-3-6"/><path d="M9 14v3"/><path d="M15 14v3"/>',
    "fork": '<path d="M7 3v6a2 2 0 0 0 4 0V3"/><path d="M9 11v10"/><path d="M17 21V3c-2 1.5-3 4-3 7v3h3"/>',
    "bolt": '<path d="M13 2.5 4.5 13.5H11l-1 8L18.5 10.5H12z"/>',
    "glass": '<path d="M7 3.5h10l-.6 4.5a4.4 4.4 0 0 1-8.8 0z"/><path d="M12 12.5v8"/><path d="M8.5 20.5h7"/>',
    "book": '<path d="M4 5a2 2 0 0 1 2-2h13v15H6a2 2 0 0 0-2 2z"/><path d="M4 20a2 2 0 0 0 2 2h13v-4"/>',
    "game": '<path d="M7 7.5h10a4.5 4.5 0 0 1 4.4 5.5l-.8 3.5a2.5 2.5 0 0 1-4.4 1L14.5 15.5h-5l-1.7 2a2.5 2.5 0 0 1-4.4-1l-.8-3.5A4.5 4.5 0 0 1 7 7.5z"/><path d="M8 10.5v3"/><path d="M6.5 12h3"/><path d="M15.5 11.5h0"/><path d="M17.5 13h0"/>',
    "card": '<rect x="2.5" y="5.5" width="19" height="13" rx="2"/><path d="M2.5 10h19"/><path d="M6.5 15h4"/>',
    "tag": '<path d="M3.5 12.5V4h8.5l8.5 8.5-8.5 8.5z"/><circle cx="8" cy="8.5" r="1.5"/>',
    # page and section icons
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "history": '<path d="M3.5 12a8.5 8.5 0 1 0 2.5-6"/><path d="M3.5 3.5V8h4.5"/><path d="M12 8v4l3 2"/>',
    "scale": '<path d="M12 4v16"/><path d="M7.5 20.5h9"/><path d="M5 7.5h14"/><path d="M5 7.5 2.5 13a3 3 0 0 0 5 0z"/><path d="M19 7.5 16.5 13a3 3 0 0 0 5 0z"/>',
    "up": '<path d="M5 15.5l7-7 7 7"/>',
    "down": '<path d="M5 8.5l7 7 7-7"/>',
    "arrow": '<path d="M5 12h14"/><path d="M13 6l6 6-6 6"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    "gift": '<rect x="3.5" y="8.5" width="17" height="4" rx="1"/><path d="M5 12.5v8h14v-8"/><path d="M12 8.5v12"/><path d="M12 8.5C10 8.5 7.5 7.8 7.5 6a2 2 0 0 1 4-.5L12 8.5l.5-3a2 2 0 0 1 4 .5c0 1.8-2.5 2.5-4.5 2.5z"/>',
    "rss": '<path d="M5 11a8 8 0 0 1 8 8"/><path d="M5 5a14 14 0 0 1 14 14"/><circle cx="6" cy="18" r="1.2"/>',
    "grid": '<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>',
    "globe": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17"/><path d="M12 3.5c2.3 2.3 3.5 5.2 3.5 8.5s-1.2 6.2-3.5 8.5c-2.3-2.3-3.5-5.2-3.5-8.5S9.7 5.8 12 3.5z"/>',
    "trophy": '<path d="M8 4h8v5a4 4 0 0 1-8 0z"/><path d="M8 6H5a3 3 0 0 0 3 4"/><path d="M16 6h3a3 3 0 0 1-3 4"/><path d="M12 13v4"/><path d="M8.5 20.5h7l-1-3.5h-5z"/>',
}

# first matching keyword wins, so the narrower words come first
CATEGORY_RULES = [
    ("food delivery|takeaway", "scooter"), ("dine|restaurant|food", "fork"), ("grocer", "basket"),
    ("beauty service|spa|salon", "sparkle"), ("cosmetic|beauty", "lipstick"), ("fashion|apparel|cloth", "shirt"),
    ("travel|flight|hotel", "plane"), ("furniture|decor", "sofa"), ("home|living", "home"),
    ("survey", "clipboard"), ("tool|service", "wrench"), ("tech|computer", "laptop"), ("electronic", "plug"),
    ("fitness|sport|gym", "dumbbell"), ("health|pharma|medic", "pulse"), ("telco|mobile|phone", "phone"),
    ("learning|education|course", "cap"), ("invest|crypto|trading", "trend"), ("bank|finance|loan", "bank"),
    ("insurance", "shield"), ("pet", "paw"), ("baby|kid|toy", "baby"), ("transport|car|ride", "car"),
    ("utilit|energy|power", "bolt"), ("alcohol|wine|liquor|beer", "glass"), ("book|stationer", "book"),
    ("game|gaming", "game"), ("top-up|top up|gift card|voucher", "card"), ("marketplace|department|shop", "bag"),
    ("activit|experience|event|ticket", "ticket"), ("lifestyle", "heart"),
]


def svg(name, size=24, cls="ic"):
    return (f'<svg class="{cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{P.get(name, P["tag"])}</svg>')


def category_icon_name(category):
    c = (category or "").lower()
    for pattern, name in CATEGORY_RULES:
        if re.search(pattern, c):
            return name
    return "tag"


def category_icon(category, size=24, cls="ic"):
    return svg(category_icon_name(category), size, cls)
