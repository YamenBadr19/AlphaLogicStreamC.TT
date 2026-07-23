"""
news_feed.py — Finnhub News & Economic Calendar Feed v5.0.0
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Primary  : Finnhub /news?category=forex  +  /calendar/economic
Fallback : ForexFactory HTML scrape (used when NEWS_API_KEY is absent)

Confluence filter:
  - Blocks trading if a HIGH-impact USD/XAU event is within ±NEWS_WINDOW_MIN
    (default 30 min).
  - All events stored in memory; refreshed every NEWS_REFRESH_MIN (default 15).

Usage:
    feed = NewsFeed()
    feed.start()                    # background refresh thread
    if feed.is_high_impact_window():
        logger.info("News block active")
    feed.stop()
"""

from __future__ import annotations

import os
import logging
import threading
import time
import json
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, field
from typing import Optional

import requests

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# Config
# ──────────────────────────────────────────────

NEWS_API_KEY: Optional[str] = os.getenv("NEWS_API_KEY") or os.getenv("FINNHUB_API_KEY")
NEWS_WINDOW_MIN: int = int(os.getenv("NEWS_WINDOW_MIN", "15"))  # نافذة الحظر ±15 دقيقة
NEWS_REFRESH_MIN: int = int(os.getenv("NEWS_REFRESH_MIN", "15"))
FINNHUB_BASE = "https://finnhub.io/api/v1"

HIGH_IMPACT_CURRENCIES = {"USD", "XAU"}

# ──────────────────────────────────────────────
# Data model
# ──────────────────────────────────────────────

@dataclass
class EconomicEvent:
    event_time: datetime      # UTC
    currency: str
    event_name: str
    impact: str               # "high" | "medium" | "low"
    source: str               # "finnhub" | "forexfactory"
    actual: Optional[str] = None
    forecast: Optional[str] = None
    previous: Optional[str] = None

    @property
    def is_high_impact(self) -> bool:
        return self.impact.lower() == "high" and self.currency in HIGH_IMPACT_CURRENCIES

    def minutes_until(self) -> float:
        now = datetime.now(timezone.utc)
        return (self.event_time - now).total_seconds() / 60


# ──────────────────────────────────────────────
# Finnhub fetcher
# ──────────────────────────────────────────────

def _fetch_finnhub_calendar() -> list[EconomicEvent]:
    """Fetch the next 7-day economic calendar from Finnhub."""
    if not NEWS_API_KEY:
        return []

    now = datetime.now(timezone.utc)
    from_date = now.strftime("%Y-%m-%d")
    to_date = (now + timedelta(days=7)).strftime("%Y-%m-%d")

    url = f"{FINNHUB_BASE}/calendar/economic"
    params = {"token": NEWS_API_KEY, "from": from_date, "to": to_date}

    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        events_raw = data.get("economicCalendar", [])
    except Exception as e:
        logger.warning("Finnhub calendar fetch failed: %s", e)
        return []

    events: list[EconomicEvent] = []
    for ev in events_raw:
        try:
            # Finnhub returns UNIX timestamp in "time" field
            ts = ev.get("time") or ev.get("date")
            if isinstance(ts, (int, float)):
                event_time = datetime.fromtimestamp(ts, tz=timezone.utc)
            elif isinstance(ts, str):
                # Try ISO or date-only
                try:
                    event_time = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    event_time = datetime.strptime(ts, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            else:
                continue

            impact_raw = str(ev.get("impact", "")).lower()
            # Finnhub uses 1/2/3 or "low"/"medium"/"high"
            impact_map = {"1": "low", "2": "medium", "3": "high",
                          "low": "low", "medium": "medium", "high": "high"}
            impact = impact_map.get(impact_raw, "low")

            events.append(EconomicEvent(
                event_time=event_time,
                currency=ev.get("country", "").upper() or "USD",
                event_name=ev.get("event", ev.get("name", "Unknown")),
                impact=impact,
                source="finnhub",
                actual=str(ev["actual"]) if ev.get("actual") is not None else None,
                forecast=str(ev["estimate"]) if ev.get("estimate") is not None else None,
                previous=str(ev["prev"]) if ev.get("prev") is not None else None,
            ))
        except Exception as e:
            logger.debug("Skipping malformed Finnhub event %s: %s", ev, e)

    logger.info("Finnhub: loaded %d economic events", len(events))
    return events


def _fetch_finnhub_forex_news() -> list[dict]:
    """Fetch latest forex news headlines from Finnhub."""
    if not NEWS_API_KEY:
        return []
    try:
        resp = requests.get(
            f"{FINNHUB_BASE}/news",
            params={"category": "forex", "token": NEWS_API_KEY},
            timeout=10,
        )
        resp.raise_for_status()
        items = resp.json()
        return items[:20]  # top 20
    except Exception as e:
        logger.warning("Finnhub news fetch failed: %s", e)
        return []


# ──────────────────────────────────────────────
# ForexFactory fallback (original scraper, trimmed)
# ──────────────────────────────────────────────

def _fetch_forexfactory_fallback() -> list[EconomicEvent]:
    """Minimal ForexFactory scrape — used only when Finnhub key is absent."""
    try:
        from bs4 import BeautifulSoup

        url = "https://www.forexfactory.com/calendar"
        headers = {"User-Agent": "Mozilla/5.0 (compatible; GoldBlueprint/5.0)"}
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        rows = soup.select("tr.calendar__row")

        events: list[EconomicEvent] = []
        today = datetime.now(timezone.utc).date()

        for row in rows:
            try:
                impact_td = row.select_one("td.calendar__impact span")
                if not impact_td:
                    continue
                impact_class = impact_td.get("class", [])
                if "impact-red" in impact_class:
                    impact = "high"
                elif "impact-ora" in impact_class:
                    impact = "medium"
                else:
                    impact = "low"

                currency = (row.select_one("td.calendar__currency") or {}).get_text(strip=True)
                event_name = (row.select_one("td.calendar__event") or {}).get_text(strip=True)
                time_td = row.select_one("td.calendar__time")
                time_str = time_td.get_text(strip=True) if time_td else ""

                try:
                    t = datetime.strptime(time_str, "%I:%M%p")
                    event_time = datetime(today.year, today.month, today.day,
                                         t.hour, t.minute, tzinfo=timezone.utc)
                except Exception:
                    event_time = datetime.now(timezone.utc)

                events.append(EconomicEvent(
                    event_time=event_time,
                    currency=currency,
                    event_name=event_name,
                    impact=impact,
                    source="forexfactory",
                ))
            except Exception:
                continue

        logger.info("ForexFactory fallback: loaded %d events", len(events))
        return events

    except Exception as e:
        logger.warning("ForexFactory fallback failed: %s", e)
        return []


# ──────────────────────────────────────────────
# Main NewsFeed class
# ──────────────────────────────────────────────

class NewsFeed:
    """Thread-safe economic event feed with Finnhub primary + FF fallback."""

    def __init__(self) -> None:
        self._events: list[EconomicEvent] = []
        self._headlines: list[dict] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_refresh: Optional[datetime] = None
        self._mode: str = "finnhub" if NEWS_API_KEY else "forexfactory_fallback"

    # ── Public API ──────────────────────────────

    def start(self) -> None:
        """Start the background refresh thread."""
        self._refresh()  # immediate first load
        self._thread = threading.Thread(target=self._loop, daemon=True, name="NewsFeed")
        self._thread.start()
        logger.info("NewsFeed started (mode=%s, window=±%dmin, refresh=%dmin)",
                    self._mode, NEWS_WINDOW_MIN, NEWS_REFRESH_MIN)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)

    def is_high_impact_window(self) -> bool:
        """Return True if a high-impact USD/XAU event is within ±NEWS_WINDOW_MIN."""
        with self._lock:
            for ev in self._events:
                if ev.is_high_impact:
                    mins = ev.minutes_until()
                    if -NEWS_WINDOW_MIN <= mins <= NEWS_WINDOW_MIN:
                        logger.info(
                            "News block: %s %s in %.1f min",
                            ev.currency, ev.event_name, mins,
                        )
                        return True
        return False

    def get_upcoming_events(self, hours: int = 24) -> list[EconomicEvent]:
        """Return all events in the next N hours (high-impact first)."""
        cutoff = datetime.now(timezone.utc) + timedelta(hours=hours)
        with self._lock:
            upcoming = [
                ev for ev in self._events
                if datetime.now(timezone.utc) <= ev.event_time <= cutoff
            ]
        upcoming.sort(key=lambda e: (not e.is_high_impact, e.event_time))
        return upcoming

    def get_headlines(self) -> list[dict]:
        with self._lock:
            return list(self._headlines)

    def status(self) -> dict:
        with self._lock:
            high_count = sum(1 for e in self._events if e.is_high_impact)
            # Compute is_blocked inline (without calling is_high_impact_window)
            # to avoid re-acquiring the non-reentrant lock.
            now = datetime.now(timezone.utc)
            is_blocked = any(
                e.is_high_impact and -NEWS_WINDOW_MIN <= (e.event_time - now).total_seconds() / 60 <= NEWS_WINDOW_MIN
                for e in self._events
            )
            return {
                "mode": self._mode,
                "news_api_key_present": bool(NEWS_API_KEY),
                "last_refresh": self._last_refresh.isoformat() if self._last_refresh else None,
                "total_events": len(self._events),
                "high_impact_events": high_count,
                "is_blocked": is_blocked,
                "window_minutes": NEWS_WINDOW_MIN,
            }

    # ── Internal ────────────────────────────────

    def _refresh(self) -> None:
        if NEWS_API_KEY:
            events = _fetch_finnhub_calendar()
            headlines = _fetch_finnhub_forex_news()
        else:
            events = _fetch_forexfactory_fallback()
            headlines = []

        with self._lock:
            self._events = events
            self._headlines = headlines
            self._last_refresh = datetime.now(timezone.utc)

        logger.debug("NewsFeed refreshed: %d events, %d headlines", len(events), len(headlines))

    def _loop(self) -> None:
        interval = NEWS_REFRESH_MIN * 60
        while not self._stop_event.wait(timeout=interval):
            try:
                self._refresh()
            except Exception as e:
                logger.error("NewsFeed refresh error: %s", e)


# ──────────────────────────────────────────────
# Singleton for import convenience
# ──────────────────────────────────────────────

_feed: Optional[NewsFeed] = None


def get_feed() -> NewsFeed:
    global _feed
    if _feed is None:
        _feed = NewsFeed()
    return _feed


# ──────────────────────────────────────────────
# CLI smoke-test
# ──────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    feed = NewsFeed()
    feed.start()
    time.sleep(3)
    print(json.dumps(feed.status(), indent=2, default=str))
    upcoming = feed.get_upcoming_events(48)
    print(f"\nUpcoming high-impact events (next 48h): {sum(1 for e in upcoming if e.is_high_impact)}")
    for ev in upcoming[:10]:
        tag = "🔴" if ev.is_high_impact else "🟡"
        print(f"  {tag} {ev.event_time.strftime('%Y-%m-%d %H:%M')} UTC | "
              f"{ev.currency:4} | {ev.event_name} [{ev.impact}]")
    feed.stop()
