import os, time, json, urllib.parse
from datetime import datetime, timezone, timedelta
import feedparser, httpx
from groq import Groq

client = Groq(api_key=os.environ["GROQ_API_KEY"])
HEADERS = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"}

def make_url(codes, path, query=""):
    return urllib.parse.urlunparse(("https", "".join(map(chr, codes)), path, "", query, ""))

GNEWS_HOST = (110,101,119,115,46,103,111,111,103,108,101,46,99,111,109)
MEDRXIV_HOST = (99,111,110,110,101,99,116,46,109,101,100,114,120,105,118,46,111,114,103)
GDELT_HOST = (97,112,105,46,103,100,101,108,116,112,114,111,106,101,99,116,46,111,114,103)

def gnews_rss(query, hl="en-IN", gl="IN"):
    lang, _, _ = hl.partition("-")
    q = urllib.parse.urlencode({"q": query, "hl": hl, "gl": gl, "ceid": f"{gl}:{lang}"})
    return make_url(GNEWS_HOST, "/rss/search", q)

RSS_FEEDS = {
    "ADVANCE": (make_url(MEDRXIV_HOST, "/medrxiv_xml.php", "subject=Radiology_and_Imaging"),),
    "FELLOWSHIP": (
        gnews_rss('"radiology fellowship" applications OR open OR 2026 OR 2027 when:14d', "en-IN", "IN"),
        gnews_rss('"radiology fellowship" OR "FRCR" fellowship when:14d', "en-GB", "GB"),
    ),
    "WEBINAR": (
        gnews_rss('"radiology webinar" OR "imaging webinar" free OR register when:14d', "en-US", "US"),
        gnews_rss('"IRIA" OR "RSNA" OR "ESR" radiology webinar when:14d', "en-IN", "IN"),
    ),
    "VACANCY": (
        gnews_rss('"consultant radiologist" vacancy OR recruitment OR hiring when:14d', "en-IN", "IN"),
        gnews_rss('"radiologist" vacancy OR job Gujarat OR Jamnagar OR Rajasthan OR India when:14d', "en-IN", "IN"),
    ),
}

alerts = json.load(open("alerts.json")) if os.path.exists("alerts.json") else []
seen = {a.get("url") for a in alerts}
recent = [a.get("title") for a in alerts[:30]]
candidates = []

with httpx.Client(headers=HEADERS, timeout=15, follow_redirects=True) as http:
    for cat, urls in RSS_FEEDS.items():
        for url in urls:
            try:
                for e in feedparser.parse(http.get(url).text).entries[:5]:
                    lk = e.get("link", "")
                    if lk and lk not in seen:
                        seen.add(lk)
                        candidates.append((cat, e.get("title", ""), e.get("summary", ""), lk))
            except Exception:
                pass
    gdelt_base = make_url(GDELT_HOST, "/api/v2/doc/doc")
    for kw in ("radiology fellowship", "radiology webinar", "radiologist vacancy"):
        time.sleep(1.2)
        try:
            r = http.get(f"{gdelt_base}?query={urllib.parse.quote(kw)}&mode=artlist&maxrecords=5&timespan=7d&format=json")
            if r.status_code == 200 and r.text.strip().startswith("{"):
                for art in r.json().get("articles", []):
                    lk = art.get("url", "")
                    if lk and lk not in seen:
                        seen.add(lk)
                        candidates.append(("GLOBAL_PRESS", art.get("title", ""), f"{art.get('domain')} ({art.get('sourcecountry')})", lk))
        except Exception:
            pass

ist = timezone(timedelta(hours=5, minutes=30))
new_items, counts = [], {}

for cat, title, summary, link in candidates:
    try:
        prompt = f"""Intelligence filter for a Diagnostic Radiologist in Jamnagar, Gujarat, India.
Category: {cat} | Title: {title} | Details: {summary[:1000]}
Already Alerted: {json.dumps(recent[-25:])}
Score 1-10 on immediate utility (8-10: open radiology fellowship, free webinar/CME, consultant radiologist vacancy in Gujarat/Jamnagar/India/UK/Gulf, or major imaging breakthrough).
Return JSON: {{"score": <int>, "tag": "<FELLOWSHIP|WEBINAR|VACANCY|ADVANCE>", "headline": "<max 10 words>", "takeaway": "<max 22 words>"}}"""
        resp = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            temperature=0.1,
        )
        res = json.loads(next(iter(resp.choices)).message.content)
        tag = res.get("tag", cat)
        if res.get("score", 0) >= 8 and counts.get(tag, 0) < 2 and len(new_items) < 6:
            hl = res.get("headline", title)
            recent.append(hl)
            new_items.append({"tag": tag, "title": hl, "body": res.get("takeaway", ""), "url": link, "created_at": datetime.now(ist).strftime("%d %b, %I:%M %p")})
            counts[tag] = counts.get(tag, 0) + 1
    except Exception:
        pass

alerts = (new_items + alerts)[:100]
json.dump(alerts, open("alerts.json", "w"), indent=2)
print(f"Added {len(new_items)} new alerts.")
