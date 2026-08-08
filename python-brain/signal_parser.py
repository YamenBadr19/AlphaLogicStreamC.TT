"""
signal_parser.py — Multi-Format Signal Parser v5.0.0
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Parses trading signals in four formats:
  1. Formal structured (XAUUSD BUY @ 2320, SL: 2300, TP: 2350)
  2. American casual (gold long 2320 stop 2300 target 2350)
  3. Arabic/Syrian colloquial (ذهب شراء 2320 وقف 2300 هدف 2350)
  4. Mixed (any combination of the above)

Returns a normalised ParsedSignal dataclass or None on failure.
"""

from __future__ import annotations

import re
import logging
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# Data model
# ──────────────────────────────────────────────

@dataclass
class ParsedSignal:
    symbol: str                        # e.g. "XAUUSD"
    direction: str                     # "BUY" | "SELL"
    entry: float
    sl: float
    tp: list[float] = field(default_factory=list)
    raw_text: str = ""
    confidence: float = 1.0           # 0-1 parse confidence score
    format_detected: str = "unknown"  # "formal" | "american" | "arabic" | "mixed"

    @property
    def risk_reward(self) -> Optional[float]:
        if not self.tp:
            return None
        tp1 = self.tp[0]
        sl_dist = abs(self.entry - self.sl)
        tp_dist = abs(tp1 - self.entry)
        return round(tp_dist / sl_dist, 2) if sl_dist else None


# ──────────────────────────────────────────────
# Symbol normalisation
# ──────────────────────────────────────────────

SYMBOL_ALIASES: dict[str, str] = {
    # Gold
    "gold": "XAUUSD", "ذهب": "XAUUSD", "xauusd": "XAUUSD",
    "au": "XAUUSD", "xau": "XAUUSD",
    "paxgusd": "PAXGUSD", "paxgusdt": "PAXGUSDT",
    "paxg": "PAXGUSD",
    # Silver
    "silver": "XAGUSD", "فضة": "XAGUSD", "xagusd": "XAGUSD",
    # Oil
    "oil": "USOIL", "بترول": "USOIL", "نفط": "USOIL", "usoil": "USOIL",
    "wti": "USOIL", "crude": "USOIL",
    # Indices
    "nasdaq": "NAS100", "nas100": "NAS100",
    "dj": "US30", "dow": "US30", "us30": "US30",
    "sp500": "US500", "us500": "US500",
    # Forex majors
    "eurusd": "EURUSD", "euro": "EURUSD",
    "gbpusd": "GBPUSD", "cable": "GBPUSD",
    "usdjpy": "USDJPY", "yen": "USDJPY",
}

DIRECTION_ALIASES: dict[str, str] = {
    # English
    "buy": "BUY", "long": "BUY", "call": "BUY", "bull": "BUY", "up": "BUY",
    "sell": "SELL", "short": "SELL", "put": "SELL", "bear": "SELL", "down": "SELL",
    # Arabic
    "شراء": "BUY", "شرا": "BUY", "buy": "BUY",
    "بيع": "SELL", "بيع": "SELL",
}


def _normalise_symbol(raw: str) -> Optional[str]:
    key = raw.strip().lower()
    if key in SYMBOL_ALIASES:
        return SYMBOL_ALIASES[key]
    if re.fullmatch(r"paxg(?:usdt|usd)?", key):
        return "PAXGUSD" if key.endswith("usd") or key == "paxg" else "PAXGUSDT"
    return raw.upper() if re.fullmatch(r"[A-Z]{3,8}", raw.upper()) else None


def _find_explicit_symbol(text: str) -> Optional[str]:
    """Prefer an explicit symbol label such as 'Symbol: PAXGUSD' over generic aliases."""
    for pattern in (
        r"\b(?:symbol|pair|الزوج)\b\s*[:：]\s*([A-Za-z]{2,10})",
        r"\b(?:symbol|pair|الزوج)\b\s*[:：]\s*([A-Za-z]{2,10})",
    ):
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            symbol = _normalise_symbol(m.group(1))
            if symbol:
                return symbol

    for token in re.findall(r"[A-Za-z]{2,10}", text):
        symbol = _normalise_symbol(token)
        if symbol in {"PAXGUSD", "PAXGUSDT"}:
            return symbol
    return None


def _normalise_direction(raw: str) -> Optional[str]:
    return DIRECTION_ALIASES.get(raw.strip().lower())


# ──────────────────────────────────────────────
# Price extraction helpers
# ──────────────────────────────────────────────

# Matches numbers like 2320, 2320.50, 23205 (will be auto-scaled)
_PRICE_RE = re.compile(r"\b(\d{3,6}(?:\.\d{1,2})?)\b")

def _extract_prices(text: str) -> list[float]:
    """Return all plausible price numbers found in text."""
    return [float(m) for m in _PRICE_RE.findall(text)]


def _scale_price(p: float) -> float:
    """Auto-scale raw integers — e.g. 23205 → 2320.5 for gold."""
    if p > 10000:
        return round(p / 10, 1)
    return p


# ──────────────────────────────────────────────
# Format-specific parsers
# ──────────────────────────────────────────────

# Formal: XAUUSD BUY @ 2320 SL 2300 TP1 2350 TP2 2380
_FORMAL_RE = re.compile(
    r"(?P<symbol>[A-Za-zذهبفضةبترولنفط]{2,10})"
    r"\s+"
    r"(?P<dir>buy|sell|شراء|شرا|بيع)"
    r"\s*(?:@|at|entry|دخول)?\s*"
    r"(?P<entry>\d{3,6}(?:\.\d{1,2})?)"
    r"(?:.*?(?:sl|stop|وقف|stoploss|s\.l\.?)\s*:?\s*(?P<sl>\d{3,6}(?:\.\d{1,2})?))"
    r"(?P<tps>(?:.*?(?:tp\d?|target|هدف|take\s*profit)\s*:?\s*\d{3,6}(?:\.\d{1,2})?)+)",
    re.IGNORECASE | re.DOTALL,
)

_TP_NUM_RE = re.compile(
    r"(?:tp\d?|target|هدف|take\s*profit)\s*:?\s*(\d{3,6}(?:\.\d{1,2})?)",
    re.IGNORECASE,
)


def _parse_formal(text: str) -> Optional[ParsedSignal]:
    m = _FORMAL_RE.search(text)
    if not m:
        return None
    symbol = _normalise_symbol(m.group("symbol"))
    direction = _normalise_direction(m.group("dir"))
    if not symbol or not direction:
        return None
    entry = _scale_price(float(m.group("entry")))
    sl = _scale_price(float(m.group("sl")))
    tps = [_scale_price(float(x)) for x in _TP_NUM_RE.findall(m.group("tps"))]
    return ParsedSignal(
        symbol=symbol,
        direction=direction,
        entry=entry,
        sl=sl,
        tp=tps,
        raw_text=text,
        confidence=0.95,
        format_detected="formal",
    )


# American casual: "gold long 2320 stop 2300 target 2350"
_AMERICAN_RE = re.compile(
    r"(?P<symbol>gold|silver|oil|crude|nasdaq|dow|euro|cable|[A-Z]{3,8})"
    r"\s+"
    r"(?P<dir>long|short|buy|sell|call|put)"
    r"\s+"
    r"(?P<entry>\d{3,6}(?:\.\d{1,2})?)"
    r"(?:.*?(?:stop|sl)\s+(?P<sl>\d{3,6}(?:\.\d{1,2})?))"
    r"(?:.*?(?:target|tp)\s+(?P<tp>\d{3,6}(?:\.\d{1,2})?))?",
    re.IGNORECASE | re.DOTALL,
)


def _parse_american(text: str) -> Optional[ParsedSignal]:
    m = _AMERICAN_RE.search(text)
    if not m:
        return None
    symbol = _normalise_symbol(m.group("symbol"))
    direction = _normalise_direction(m.group("dir"))
    if not symbol or not direction:
        return None
    entry = _scale_price(float(m.group("entry")))
    sl_raw = m.group("sl")
    if not sl_raw:
        return None
    sl = _scale_price(float(sl_raw))
    tps = [_scale_price(float(m.group("tp")))] if m.group("tp") else []
    return ParsedSignal(
        symbol=symbol,
        direction=direction,
        entry=entry,
        sl=sl,
        tp=tps,
        raw_text=text,
        confidence=0.85,
        format_detected="american",
    )


# Arabic/Syrian: "ذهب شراء 2320 وقف 2300 هدف 2350"
_ARABIC_RE = re.compile(
    r"(?P<symbol>ذهب|فضة|بترول|نفط|[A-Za-z]{3,8})"
    r"\s*"
    r"(?P<dir>شراء|شرا|بيع)"
    r"\s+"
    r"(?P<entry>\d{3,6}(?:\.\d{1,2})?)"
    r"(?:.*?(?:وقف|sl)\s*:?\s*(?P<sl>\d{3,6}(?:\.\d{1,2})?))"
    r"(?:.*?(?:هدف|tp)\s*:?\s*(?P<tp>\d{3,6}(?:\.\d{1,2})?))?",
    re.DOTALL,
)


def _parse_arabic(text: str) -> Optional[ParsedSignal]:
    m = _ARABIC_RE.search(text)
    if not m:
        return None
    symbol = _normalise_symbol(m.group("symbol"))
    direction = _normalise_direction(m.group("dir"))
    if not symbol or not direction:
        return None
    entry = _scale_price(float(m.group("entry")))
    sl_raw = m.group("sl")
    if not sl_raw:
        return None
    sl = _scale_price(float(sl_raw))
    tps = [_scale_price(float(m.group("tp")))] if m.group("tp") else []
    return ParsedSignal(
        symbol=symbol,
        direction=direction,
        entry=entry,
        sl=sl,
        tp=tps,
        raw_text=text,
        confidence=0.90,
        format_detected="arabic",
    )


# ──────────────────────────────────────────────
# Mixed / heuristic fallback
# ──────────────────────────────────────────────

def _parse_mixed(text: str) -> Optional[ParsedSignal]:
    """
    Last-resort heuristic: find the first recognised symbol, direction,
    then positionally assign entry/SL/TP from remaining numbers.
    """
    text_lower = text.lower()

    # Find symbol
    symbol = _find_explicit_symbol(text)
    if not symbol:
        for alias, sym in SYMBOL_ALIASES.items():
            if alias in text_lower:
                symbol = sym
                break
    if not symbol:
        # Try formal ticker pattern
        m = re.search(r"\b([A-Z]{3,8})\b", text.upper())
        if m:
            symbol = _normalise_symbol(m.group(1))

    # Find direction
    direction = None
    for alias, d in DIRECTION_ALIASES.items():
        if alias in text_lower:
            direction = d
            break

    if not symbol or not direction:
        return None

    prices = [_scale_price(p) for p in _extract_prices(text)]
    if len(prices) < 2:
        return None

    entry = prices[0]
    # SL is the price furthest from entry, TP the closest above/below
    if direction == "BUY":
        candidates_sl = [p for p in prices[1:] if p < entry]
        candidates_tp = [p for p in prices[1:] if p > entry]
    else:
        candidates_sl = [p for p in prices[1:] if p > entry]
        candidates_tp = [p for p in prices[1:] if p < entry]

    if not candidates_sl:
        return None

    sl = min(candidates_sl, key=lambda x: abs(x - entry)) if direction == "BUY" else max(candidates_sl, key=lambda x: abs(x - entry))
    tps = sorted(candidates_tp, key=lambda x: abs(x - entry))

    return ParsedSignal(
        symbol=symbol,
        direction=direction,
        entry=entry,
        sl=sl,
        tp=tps[:3],  # max 3 TPs
        raw_text=text,
        confidence=0.60,
        format_detected="mixed",
    )


# ──────────────────────────────────────────────
# Public interface
# ──────────────────────────────────────────────

def parse_signal(text: str) -> Optional[ParsedSignal]:
    """
    Try parsers in order of confidence. Return the first successful result.
    Returns None if no valid signal could be extracted.
    """
    if not text or len(text.strip()) < 10:
        return None

    for parser_fn in (_parse_formal, _parse_arabic, _parse_american, _parse_mixed):
        try:
            result = parser_fn(text)
            if result:
                logger.debug(
                    "Signal parsed via %s: %s %s @ %.2f SL %.2f TP %s",
                    result.format_detected,
                    result.symbol,
                    result.direction,
                    result.entry,
                    result.sl,
                    result.tp,
                )
                return result
        except Exception as e:
            logger.warning("Parser %s raised: %s", parser_fn.__name__, e)

    logger.debug("No signal parsed from text: %s", text[:80])
    return None


# ──────────────────────────────────────────────
# Adapter objects — imported by telegram_listener as
#   from signal_parser import signal_parser, command_parser
# ──────────────────────────────────────────────

class _ParsedSignalAdapter:
    """Wraps ParsedSignal to expose the field names telegram_listener expects."""
    def __init__(self, ps: ParsedSignal, raw_text: str, reply_to_id=None):
        self.symbol        = ps.symbol
        self.side          = ps.direction          # "BUY" | "SELL"
        self.direction     = ps.direction
        self.entry_price   = ps.entry
        self.stop_loss     = ps.sl
        self.take_profit   = ps.tp[0] if ps.tp else 0.0
        self.tp_levels     = ps.tp
        self.format_type   = ps.format_detected
        self.raw_message   = raw_text
        self.confidence    = ps.confidence
        self.reply_to_id   = reply_to_id


class _SignalParserAdapter:
    """signal_parser object used by telegram_listener."""
    def parse(self, text: str, reply_to_id=None) -> Optional[_ParsedSignalAdapter]:
        result = parse_signal(text)
        if result is None:
            return None
        return _ParsedSignalAdapter(result, text, reply_to_id)


class _CommandParserAdapter:
    """
    يكشف أوامر إدارة الصفقات من ردود تليجرام.
    يُرجع: 'close' | 'breakeven' | 'partial_close' | None
    """
    # إغلاق صفقة بعينها بالرد عليها
    _CLOSE_PATTERNS = [
        r"\b(سكرها|اسكرها|اغلق|إغلاق|close\s*it|close\s*this|exit|close)\b",
    ]
    # تأمين جزئي + breakeven
    _PARTIAL_PATTERNS = [
        r"\b(partial|close\s*half|half|أمن\s*وخذ|وخذ\s*ثاني|جزئي|take\s*half)\b",
    ]
    # تأمين كامل (breakeven)
    _BE_PATTERNS = [
        r"\b(be|breakeven|break[-_]?even|أمن|آمن|secure|lock|تأمين|يأمن)\b",
    ]

    def parse_command(self, text: str) -> Optional[str]:
        import re
        t = text.strip().lower()
        # الترتيب مهم: close > partial > be
        for p in self._CLOSE_PATTERNS:
            if re.search(p, t, re.IGNORECASE | re.UNICODE):
                return "close"
        for p in self._PARTIAL_PATTERNS:
            if re.search(p, t, re.IGNORECASE | re.UNICODE):
                return "partial_close"
        for p in self._BE_PATTERNS:
            if re.search(p, t, re.IGNORECASE | re.UNICODE):
                return "breakeven"
        return None


# Module-level singletons (imported by telegram_listener)
signal_parser   = _SignalParserAdapter()
command_parser  = _CommandParserAdapter()


# ──────────────────────────────────────────────
# CLI smoke-test
# ──────────────────────────────────────────────

if __name__ == "__main__":
    import json

    samples = [
        # Formal
        "XAUUSD BUY @ 2320\nSL: 2300\nTP1: 2350\nTP2: 2380",
        # American casual
        "gold long 2320 stop 2300 target 2360",
        # Arabic
        "ذهب شراء 2315 وقف 2295 هدف 2340",
        # Mixed
        "Gold SELL now 2330 — SL هدف 2310 target 2280",
        # Should fail
        "Just a random message with no signal",
    ]

    for s in samples:
        result = parse_signal(s)
        if result:
            print(json.dumps({
                "format": result.format_detected,
                "symbol": result.symbol,
                "direction": result.direction,
                "entry": result.entry,
                "sl": result.sl,
                "tp": result.tp,
                "rr": result.risk_reward,
                "confidence": result.confidence,
            }, ensure_ascii=False, indent=2))
        else:
            print(f"[no signal] {s[:40]!r}")
        print()
