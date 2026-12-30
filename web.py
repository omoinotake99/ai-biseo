"""키와 토큰 없이 쓰는 날씨·웹검색. 물어본 지역이나 검색어만 보내고 다른 정보는 보내지 않음."""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

CODES = {0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림", 45: "안개", 48: "짙은 안개", 51: "약한 이슬비", 53: "이슬비", 55: "강한 이슬비",
         56: "어는 이슬비", 57: "어는 이슬비", 61: "약한 비", 63: "비", 65: "강한 비", 66: "어는 비", 67: "강한 어는 비", 71: "약한 눈", 73: "눈",
         75: "많은 눈", 77: "싸락눈", 80: "약한 소나기", 81: "소나기", 82: "강한 소나기", 85: "눈 소나기", 86: "강한 눈 소나기",
         95: "천둥 번개", 96: "우박을 동반한 천둥 번개", 99: "우박을 동반한 천둥 번개"}


def get(url, **params):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "Mozilla/5.0 AIBiseo"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.read(2_000_000)


def weather(place, lat, lon):
    lat, lon = float(lat), float(lon)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return {"error": "좌표가 잘못됨"}
    j = json.loads(get("https://api.open-meteo.com/v1/forecast", latitude=round(lat, 2), longitude=round(lon, 2), timezone="auto", forecast_days=7,
                       current="temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
                       daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max", wind_speed_unit="ms"))
    c, d = j["current"], j["daily"]
    return {"place": place, "now": {"time": c["time"], "sky": CODES.get(c["weather_code"], "알 수 없음"), "temp_c": c["temperature_2m"],
                                    "feels_c": c["apparent_temperature"], "humidity": c["relative_humidity_2m"], "rain_mm": c["precipitation"],
                                    "wind_ms": c["wind_speed_10m"]},
            "days": [{"date": d["time"][i], "sky": CODES.get(d["weather_code"][i], "알 수 없음"), "high_c": d["temperature_2m_max"][i],
                      "low_c": d["temperature_2m_min"][i], "rain_chance": d["precipitation_probability_max"][i]} for i in range(len(d["time"]))]}


_news = {}        # 검색어 → (시각, 결과)
_rest_until = 0.0  # 뉴스 서비스가 잠시 쉬라고 하면(429) 그때까지 묻지 않음


def news(q):
    global _rest_until
    now = time.time()
    if q in _news and now - _news[q][0] < 600:
        return _news[q][1]
    if now < _rest_until:
        return []
    try:
        root = ET.fromstring(get("https://news.google.com/rss/search", q=q, hl="ko", gl="KR", ceid="KR:ko"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            _rest_until = now + 600
            return []
        raise
    r = [{"title": i.findtext("title", "")[:150], "date": i.findtext("pubDate", "")[:16]} for i in root.findall(".//item")[:8]]
    if len(_news) > 50:
        _news.clear()
    _news[q] = (now, r)
    return r


def search(query):
    """최근 소식(구글 뉴스 제목)과 백과(위키백과 첫머리)."""
    query, out, bad = str(query).strip()[:200], {}, 0
    if not query:
        return {"error": "검색어가 비어 있음"}
    try:
        out["news"] = news(query)
    except Exception:
        bad += 1
    try:
        j = json.loads(get("https://ko.wikipedia.org/w/api.php", action="query", generator="search", gsrsearch=query, gsrlimit=3, prop="extracts",
                           exintro=1, explaintext=1, exlimit=3, exchars=500, format="json"))
        pages = sorted(j.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 9))
        out["encyclopedia"] = [{"title": p["title"], "text": re.sub(r"\s+", " ", p.get("extract", ""))[:500]} for p in pages]
    except Exception:
        bad += 1
    return {"error": "인터넷 검색에 연결하지 못함"} if bad == 2 else out
