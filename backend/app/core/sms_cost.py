"""How many SMS a text costs, and how long a gateway phone needs to send a batch (no DB).

GSM-7 (plain English letters, digits, common symbols): 160 characters in one SMS, 153 per part when
split. Anything else (Tamil, Hindi, emoji, ₹ ...) is sent as UCS-2: 70 characters, 67 per part. So the
same message in Tamil costs about 2.3x the English one.

Android limits how many SMS one app may send: by default about 30 in 30 minutes before it asks the
user (settings global sms_outgoing_check_max_count / _interval_ms). A broadcast hits that at once; the
gateway phone's limit should be raised before an emergency, and the dashboard warns.
"""
from __future__ import annotations

import math

GSM7 = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿"
           "abcdefghijklmnopqrstuvwxyzäöñüà")
GSM7_EXT = set("^{}\\[~]|€")                    # take two septets each
ANDROID_LIMIT_PER_30MIN = 30


def encoding(text: str) -> str:
    return "GSM-7" if all(ch in GSM7 or ch in GSM7_EXT for ch in text) else "UCS-2"


def parts(text: str) -> int:
    if not text:
        return 0
    if encoding(text) == "GSM-7":
        n = sum(2 if ch in GSM7_EXT else 1 for ch in text)
        return 1 if n <= 160 else math.ceil(n / 153)
    n = len(text.encode("utf-16-le")) // 2
    return 1 if n <= 70 else math.ceil(n / 67)


def send_minutes(total_parts: int, gateways: int = 1, per_30min: int = ANDROID_LIMIT_PER_30MIN,
                 seconds_per_sms: float = 2.5) -> float:
    """Rough time to send `total_parts` texts: the Android limit window, or the phone's own speed
    (each text waits for the network's 'sent' answer, ~2-3 s) when the limit is raised."""
    if total_parts <= 0:
        return 0.0
    g = max(1, gateways)
    by_speed = total_parts * seconds_per_sms / 60 / g
    if per_30min <= 0:
        return round(by_speed, 1)
    windows = math.ceil(total_parts / (per_30min * g)) - 1
    return round(max(by_speed, windows * 30 + by_speed / max(1, windows + 1)), 1)
