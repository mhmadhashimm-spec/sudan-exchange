#!/usr/bin/env python3
"""Poll public Telegram/Sudanakhbar bulletins and update rates.json only on new data.

Only complete, explicitly labelled parallel-market buy/sell prices are accepted.
Missing currencies or sides remain absent so the app displays an em dash.
"""
from __future__ import annotations

import html
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "rates.json"
SOURCES = [
    ("Telegram — قناة الموازي", "https://t.me/s/sudan_xe", "telegram"),
    ("Sudanakhbar", "https://www.sudanakhbar.com/business-news/currency-rates-prices/feed", "sudanakhbar"),
]
USER_AGENT = "Mozilla/5.0 (compatible; SudanExchangeRateMonitor/1.0)"
MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4,
    "مايو": 5, "يونيو": 6, "يوليو": 7, "أغسطس": 8, "اغسطس": 8,
    "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
ALIASES = {
    "USD": ("الدولار الأمريكي", "الدولار الامريكي", "الدولار الأميركي", "الدولار الاميركي", "الدولار"),
    "SAR": ("الريال السعودي",),
    "AED": ("الدرهم الإماراتي", "الدرهم الاماراتي"),
    "EGP": ("الجنيه المصري", "الجنية المصري"),
    "QAR": ("الريال القطري",),
    "OMR": ("الريال العماني", "الريال العُماني"),
    "KWD": ("الدينار الكويتي",),
    "EUR": ("اليورو",),
    "GBP": ("الجنيه الإسترليني", "الجنيه الاسترليني"),
}


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items: list[tuple[str, str]] = []
        self.href: str | None = None
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            self.href = dict(attrs).get("href")
            self.text = []

    def handle_data(self, data):
        if self.href is not None:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.href is not None:
            self.items.append((self.href, " ".join(" ".join(self.text).split())))
            self.href = None
            self.text = []


def get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "ar,en;q=0.8"})
    with urllib.request.urlopen(request, timeout=25) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        return response.read().decode("utf-8", errors="replace")


def plain(source: str) -> str:
    source = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", source)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", source))).strip().translate(ARABIC_DIGITS)


def source_datetime(raw: str, body: str) -> tuple[datetime, str] | None:
    # Prefer structured modified/published time where available; retain UTC offset.
    metas = re.findall(r'<meta[^>]+(?:property|itemprop|id)=["\'](?:article:modified_time|dateModified|article:published_time|datePublished)["\'][^>]+content=["\']([^"\']+)', raw, re.I)
    metas += re.findall(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|itemprop)=["\'](?:article:modified_time|dateModified|article:published_time|datePublished)', raw, re.I)
    parsed = []
    for value in metas:
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            parsed.append(stamp)
        except ValueError:
            pass
    if parsed:
        stamp = max(parsed).astimezone(timezone.utc)
        return stamp, stamp.isoformat(timespec="minutes")

    pattern = r"(\d{1,2})\s*[،,]?\s*(يناير|فبراير|مارس|أبريل|ابريل|مايو|يونيو|يوليو|أغسطس|اغسطس|سبتمبر|أكتوبر|اكتوبر|نوفمبر|ديسمبر)\s*[،,]?\s*(\d{4})(?:\s*[-،,]?\s*(\d{1,2}:\d{2})\s*(صباحًا|مساءً)?)?"
    match = re.search(pattern, body)
    if not match:
        return None
    day, month_name, year, clock, meridiem = match.groups()
    hour, minute = map(int, clock.split(":")) if clock else (12, 0)
    if meridiem == "مساءً" and hour < 12:
        hour += 12
    if meridiem == "صباحًا" and hour == 12:
        hour = 0
    try:
        stamp = datetime(int(year), MONTHS[month_name], int(day), hour, minute, tzinfo=timezone(timedelta(hours=2)))
    except ValueError:
        return None
    return stamp, stamp.isoformat(timespec="minutes")


def number_after_alias(text: str, aliases: tuple[str, ...], pattern_tail: str) -> float | None:
    for alias in aliases:
        match = re.search(re.escape(alias) + pattern_tail, text)
        if match:
            try:
                value = float(match.group(1).replace(",", ""))
                if value > 0:
                    return value
            except ValueError:
                continue
    return None


def parse_almashhad(body: str) -> tuple[dict[str, float], dict[str, float]]:
    section = body.split("أسعار العملات الأجنبية في السودان", 1)[-1]
    sell = {}
    for code, aliases in ALIASES.items():
        value = number_after_alias(section, aliases, r"[^\d]{0,100}([\d][\d,.]*)\s*(?:جنيه|جنيهًا|جنيها|جنيهات)")
        if value:
            sell[code] = value
    buy = {}
    for code, aliases in ALIASES.items():
        value = number_after_alias(body, aliases, r"[^\d]{0,180}([\d][\d,.]*)\s*(?:جنيه|جنيهًا|جنيها|جنيهات)?\s*للشراء")
        if value:
            buy[code] = value
    return buy, sell


def parse_sudanakhbar(body: str) -> tuple[dict[str, float], dict[str, float]]:
    # Parse the explicitly labelled sale table and a separate buy-rate section.
    sell = {}
    for start_match in re.finditer(r"أسعار بيع العملات مقابل الجنيه السوداني", body):
        table = body[start_match.start():start_match.start() + 4500]
        stop = re.search(r"متوسط اسعار العملات|متوسط أسعار العملات|أسعار الشراء|أسعار شراء العملات", table)
        if stop:
            table = table[:stop.start()]
        for code, aliases in ALIASES.items():
            value = number_after_alias(table, aliases, r"\s*[:：]?\s*([\d][\d,.]*)")
            if value:
                sell[code] = value
        if sell.get("USD") and len(sell) >= 5:
            break
    buy = {}
    buy_start = re.search(r"متوسط\s+اسعار\s+العملات\s+في\s+السودان\s+في\s+السوق\s+الموازي\s+الشراء\s+اليوم|متوسط\s+أسعار\s+العملات\s+في\s+السودان\s+في\s+السوق\s+الموازي\s+الشراء\s+اليوم", body)
    if buy_start:
        buy_section = body[buy_start.end():]
        for code, aliases in ALIASES.items():
            value = number_after_alias(buy_section, aliases, r"\s*[:：]?\s*([\d][\d,.]*)")
            if value:
                buy[code] = value
    return buy, sell


TELEGRAM_LABELS = {
    "USD": r"الدولار(?:\s+(?:الأمريكي|الامريكي|الأميركي|الاميركي))?",
    "SAR": r"الريال(?:\s+السعودي)?",
    "EGP": r"(?:الجنيه\s+المصري|الجنية\s+المصري|المصري)",
    "AED": r"(?:الدرهم(?:\s+الإماراتي|\s+الاماراتي)?|الإماراتي|الاماراتي)",
    "LYD": r"(?:دينار\s+ليبي|الليبي)",
    "QAR": r"(?:الريال\s+القطري|القطري)",
    "OMR": r"(?:الريال\s+العماني|العماني)",
    "EUR": r"(?:اليورو(?:\s+الأوروبي)?|اليورو)",
    "KWD": r"(?:الدينار\s+الكويتي|الكويتي)",
    "USDT": r"(?:دولار\s+رقمي\s*)?USDT",
}
RATE_TOKEN = r"([\d][\d,.]*(?:\s*[–-]\s*[\d][\d,.]*)?)"
AR_MONTH_NAMES = {1:"يناير",2:"فبراير",3:"مارس",4:"أبريل",5:"مايو",6:"يونيو",7:"يوليو",8:"أغسطس",9:"سبتمبر",10:"أكتوبر",11:"نوفمبر",12:"ديسمبر"}


def parse_rate_token(token: str):
    values = re.split(r"\s*[–-]\s*", token.strip())
    parsed = [float(value.replace(",", "")) for value in values]
    return parsed if len(parsed) > 1 else parsed[0]


def parse_telegram_rates(text: str) -> tuple[dict, dict]:
    buy, sell = {}, {}
    for code, label in TELEGRAM_LABELS.items():
        pattern = rf"(?:^|\s)(?:{label})\s*[:：]\s*شراء\s*{RATE_TOKEN}\s*(?:\||/)\s*بيع\s*{RATE_TOKEN}"
        match = re.search(pattern, text, re.I)
        if match:
            try:
                buy[code] = parse_rate_token(match.group(1))
                sell[code] = parse_rate_token(match.group(2))
            except ValueError:
                pass
    return buy, sell


def telegram_records(page_url: str) -> list[dict]:
    soup = BeautifulSoup(get(page_url), "html.parser")
    records = []
    for post in soup.select(".tgme_widget_message[data-post]"):
        content = post.select_one(".tgme_widget_message_text")
        if not content:
            continue
        text = content.get_text(" ", strip=True).translate(ARABIC_DIGITS)
        buy, sell = parse_telegram_rates(text)
        if not sell.get("USD") or len(sell) < 5:
            continue
        time_node = post.select_one(".tgme_widget_message_date time[datetime]")
        if not time_node:
            continue
        try:
            stamp = datetime.fromisoformat(time_node["datetime"].replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            continue
        post_id = post.get("data-post", "sudan_xe/unknown").split("/")[-1]
        records.append({
            "market": "parallel",
            "currency": "SDG",
            "buy": buy,
            "sell": sell,
            "source": "قناة الموازي على تلغرام",
            "source_title": f"أسعار العملات مقابل الجنيه السوداني — {stamp.day} {AR_MONTH_NAMES[stamp.month]} {stamp.year}",
            "source_url": f"https://t.me/sudan_xe/{post_id}",
            "source_updated_at": stamp.isoformat(timespec="seconds"),
            "source_updated_label": f"{stamp.day} {AR_MONTH_NAMES[stamp.month]} {stamp.year} — {stamp:%H:%M} UTC",
            "_sort": stamp.timestamp(),
        })
    return records


def article_records(source_name: str, section_url: str, kind: str) -> list[dict]:
    raw_listing = get(section_url)
    if kind == "sudanakhbar":
        root = ET.fromstring(raw_listing)
        candidates = []
        for item in root.findall(".//item")[:5]:
            href = item.findtext("link") or ""
            title = item.findtext("title") or ""
            if href:
                candidates.append((href, title))
        host = "www.sudanakhbar.com"
    else:
        parser = Links()
        parser.feed(raw_listing)
        candidates = []
        host = urllib.parse.urlparse(section_url).netloc
        for href, title in parser.items:
            if not href:
                continue
            if "/article/" not in href and kind == "almashhad":
                continue
            decoded = urllib.parse.unquote(href + " " + title)
            if "سودان" not in decoded and "السوداني" not in title:
                continue
            if not any(token in decoded for token in ("سعر", "أسعار", "العملات", "الدولار")):
                continue
            candidates.append((urllib.parse.urljoin("https://" + host, href), title))
    seen = set()
    unique_candidates = []
    for href, title in candidates:
        if not href or ("/article/" not in href and kind == "almashhad"):
            continue
        if kind == "sudanakhbar" and not re.search(r"/\d{5,}(?:/|$)", urllib.parse.urlparse(href).path):
            continue
        decoded = urllib.parse.unquote(href + " " + title)
        if "سودان" not in decoded and "السوداني" not in decoded:
            continue
        if not any(token in decoded for token in ("سعر", "أسعار", "العملات", "الدولار")):
            continue
        url = urllib.parse.urljoin("https://" + host, href)
        if url not in seen:
            seen.add(url)
            unique_candidates.append((url, title))
    records = []
    for url, title in unique_candidates[:5]:
        try:
            raw = get(url)
            body = plain(raw)
            if "الجنيه السوداني" not in body and "الجنيه السودانى" not in body:
                continue
            buy, sell = parse_almashhad(body) if kind == "almashhad" else parse_sudanakhbar(body)
            # Reject headlines or early-market notes with no complete, explicitly labelled table.
            if not sell.get("USD") or len(sell) < 5:
                continue
            stamped = source_datetime(raw, body)
            if not stamped:
                continue
            stamp, stamp_iso = stamped
            records.append({
                "market": "parallel",
                "currency": "SDG",
                "buy": buy,
                "sell": sell,
                "source": source_name,
                "source_title": title or "أسعار العملات في السودان",
                "source_url": url,
                "source_updated_at": stamp_iso,
                "source_updated_label": stamp.strftime("%d %b %Y %H:%M UTC"),
                "_sort": stamp.timestamp(),
            })
        except Exception as exc:
            print(f"{source_name}: skipped {url}: {exc}", file=sys.stderr)
    return records


def main() -> int:
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else None
    found: list[dict] = []
    for name, url, kind in SOURCES:
        try:
            if kind == "telegram":
                found.extend(telegram_records(url))
            else:
                found.extend(article_records(name, url, kind))
        except Exception as exc:
            print(f"{name}: source unavailable: {exc}", file=sys.stderr)
    if not found:
        print("No complete public market-rate bulletin found; retaining last known data.")
        return 0 if old else 1
    latest = max(found, key=lambda item: item["_sort"])
    old_stamp = None
    if old:
        try:
            old_stamp = datetime.fromisoformat(old["source_updated_at"].replace("Z", "+00:00")).timestamp()
        except Exception:
            old_stamp = 0
    if old and latest["_sort"] < (old_stamp or 0):
        print("Only older complete bulletins found; retaining last known data.")
        return 0
    latest.pop("_sort", None)
    serialized = json.dumps(latest, ensure_ascii=False, indent=2) + "\n"
    if OUT.exists() and OUT.read_text(encoding="utf-8") == serialized:
        print(f"No new complete bulletin; current source is {latest['source']} ({latest['source_updated_label']}).")
        return 0
    OUT.write_text(serialized, encoding="utf-8")
    print(f"Updated {OUT.name} from {latest['source']}: {latest['source_updated_label']} ({len(latest['sell'])} quoted sale rates, {len(latest['buy'])} quoted buy rates).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
