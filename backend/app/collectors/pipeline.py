import calendar
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
from bs4 import BeautifulSoup

INDIA = re.compile(r"\b(india|indian|bharat|msp|mandi|kharif|rabi|pm.kisan|icar|imd|nabard|fci|"
                   r"punjab|haryana|rajasthan|maharashtra|gujarat|uttar pradesh|madhya pradesh|"
                   r"bihar|odisha|west bengal|karnataka|kerala|tamil nadu|telangana|andhra pradesh|"
                   r"assam|jharkhand|chhattisgarh|uttarakhand|himachal|delhi|hyderabad)\b|₹", re.I)
AGRI = re.compile(r"\b(farm\w*|agri\w*|crop\w*|paddy|wheat|rice|cotton|pulse\w*|oilseed\w*|"
                  r"horticultur\w*|livestock|dairy|fertili[sz]er\w*|irrigation|foodgrain\w*|"
                  r"mandi|monsoon|soil|rural|millet\w*|sugarcane|procurement|sowing)\b", re.I)
TOPICS = {
    "farmer-schemes": r"\b(scheme\w*|insurance|pm.kisan|pmfby|subsid\w*)\b",
    "markets": r"\b(price\w*|market\w*|export\w*|trade|msp|mandi|procurement|import\w*)\b",
    "weather": r"\b(weather|monsoon|rain\w*|flood\w*|drought|imd|heatwave|cyclone|forecast\w*)\b",
    "technology": r"\b(technology|digital|drone\w*|innovation|sensor\w*|automation|startup\w*)\b",
    "research": r"\b(research|icar|scientist\w*|study|studies)\b",
    "policy": r"\b(policy|government|govt|minister|budget|regulation|cabinet)\b",
    "water": r"\b(irrigation|groundwater|reservoir\w*|water)\b",
}


def plain_text(value):
    return " ".join(BeautifulSoup(value or "", "html.parser").get_text(" ", strip=True).split())


def canonical_url(url, domain):
    try:
        p = urlsplit(url.strip())
        host = (p.hostname or "").lower()
        if p.scheme.lower() not in ("http", "https") or p.username or not (host == domain or host.endswith("." + domain)):
            return None
        if not p.path or p.path == "/":
            return None
        query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path, urlencode(sorted(query)), ""))
    except (ValueError, AttributeError):
        return None


def classify(text):
    scores = [(len(re.findall(pattern, text, re.I)), slug) for slug, pattern in TOPICS.items()]
    score, slug = max(scores, key=lambda pair: pair[0])
    return slug if score else "crops"


def within_window(published, now):
    return published is not None and now - timedelta(hours=24) <= published <= now


@dataclass
class Candidate:
    title: str
    summary: str
    url: str
    published_at: datetime
    category: str
    url_hash: str
    analysis_excerpt: str = ""
    relevance_context: str = ""


def parse_rss(data, domain, now, verify_context=None):
    feed = feedparser.parse(data)
    stats = {"fetched": len(feed.entries), "outside_window": 0, "missing_time": 0,
             "irrelevant": 0, "invalid": 0, "context_verified": 0, "malformed": bool(feed.bozo)}
    candidates = []
    context_attempts = 0
    for entry in feed.entries:
        raw_date = entry.get("published") or ""
        parsed = entry.get("published_parsed")
        # A date alone cannot establish a rolling 24-hour publication window.
        if not parsed or not re.search(r"\d{1,2}:\d{2}", raw_date):
            stats["missing_time"] += 1
            continue
        try:
            published = datetime.fromtimestamp(calendar.timegm(parsed), timezone.utc)
        except (ValueError, OverflowError, OSError):
            stats["missing_time"] += 1
            continue
        if not within_window(published, now):
            stats["outside_window"] += 1
            continue
        title = plain_text(entry.get("title"))
        summary = plain_text(entry.get("summary") or entry.get("description"))
        url = canonical_url(entry.get("link", ""), domain)
        if not title or not url:
            stats["invalid"] += 1
            continue
        text = title + " " + summary
        context = ""
        if not INDIA.search(text) and AGRI.search(text) and verify_context and context_attempts < 5:
            context_attempts += 1
            context = verify_context(url) or ""
            if INDIA.search(context):
                stats["context_verified"] += 1
                text += " " + context
        if not INDIA.search(text) or not AGRI.search(text):
            stats["irrelevant"] += 1
            continue
        candidates.append(Candidate(title, summary[:280], url, published, classify(text),
                                    hashlib.sha256(url.encode("utf-8")).hexdigest(), summary[:1400], context[:300]))
    return candidates, stats


def parse_pib(data, domain, now):
    """PIB's listing usually supplies dates only. Never invent a time."""
    soup = BeautifulSoup(data, "html.parser")
    heading = next((h for h in soup.select("h3")
                    if "ministry of agriculture" in plain_text(h.get_text(" ")).lower()
                    and "farmers" in h.get_text().lower()), None)
    stats = {"fetched": 0, "outside_window": 0, "missing_time": 0,
             "irrelevant": 0, "invalid": 0, "malformed": heading is None}
    if heading:
        for sibling in heading.next_siblings:
            if getattr(sibling, "name", None) == "h3":
                break
            if getattr(sibling, "name", None) == "li":
                stats["fetched"] += 1
                stats["missing_time"] += 1
    return [], stats
