import os
import json
import re
import requests

# Configuration
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
SEEN_FILE = "seen_jobs.json"

REQUIRED_SKILLS = ["sql", "excel", "power bi", "powerbi", "tableau", "python"]
EXPERIENCE_PATTERNS = [
    r"1\s*[-to]+\s*3\s*y",
    r"1\s*[-to]+\s*2\s*y",
    r"2\s*[-to]+\s*3\s*y",
    r"1\+\s*y",
    r"2\+\s*y",
    r"1-3 years",
    r"junior",
    r"associate"
]

# Free public ATS feeds (Greenhouse & Lever)
ATS_SOURCES = [
    {"type": "greenhouse", "board": "celonis", "name": "Celonis"},
    {"type": "greenhouse", "board": "deliveryhero", "name": "Delivery Hero"},
    {"type": "greenhouse", "board": "personio", "name": "Personio"},
    {"type": "greenhouse", "board": "getyourguide", "name": "GetYourGuide"},
    {"type": "lever", "board": "n26", "name": "N26"},
    {"type": "lever", "board": "revolut", "name": "Revolut"}
]

seen_ids = set()
if os.path.exists(SEEN_FILE):
    try:
        with open(SEEN_FILE, "r") as f:
            seen_ids = set(json.load(f))
    except Exception:
        seen_ids = set()

matches = []

for src in ATS_SOURCES:
    try:
        if src["type"] == "greenhouse":
            url = f"https://boards-api.greenhouse.io/v1/boards/{src['board']}/jobs?content=true"
            res = requests.get(url, timeout=12)
            jobs = res.json().get("jobs", []) if res.status_code == 200 else []
        else:
            url = f"https://api.lever.co/v0/postings/{src['board']}?mode=json"
            res = requests.get(url, timeout=12)
            jobs = res.json() if res.status_code == 200 else []
    except Exception:
        continue

    for job in jobs:
        job_id = str(job.get("id"))
        if job_id in seen_ids:
            continue

        desc = (job.get("content", "") or job.get("description", "")).lower()
        title = job.get("title", "")
        title_lower = title.lower()

        # Skill scoring
        skills_matched = [s for s in REQUIRED_SKILLS if s in desc or s in title_lower]
        exp_matched = any(re.search(pat, desc) for pat in EXPERIENCE_PATTERNS) or any(re.search(pat, title_lower) for pat in EXPERIENCE_PATTERNS)

        # Match condition: at least 2 matching core skills, or founder/analyst role with 1 skill
        if len(skills_matched) >= 2 or (("founder" in title_lower or "analyst" in title_lower) and len(skills_matched) >= 1):
            apply_url = job.get("absolute_url") or job.get("hostedUrl") or ""
            
            # Extract HR email/phone if provided directly in JD
            emails = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', desc)
            phones = re.findall(r'(?:\+91|0)?[6-9]\d{9}', desc)
            contact = emails[0] if emails else (phones[0] if phones else "Direct ATS Application Portal")

            matches.append({
                "id": job_id,
                "title": title,
                "company": src["name"],
                "skills": ", ".join(set(skills_matched)),
                "url": apply_url,
                "contact": contact
            })
            seen_ids.add(job_id)

# Send Telegram alerts
if matches and TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
    for m in matches:
        msg = (
            f"🎯 *New Job Alert*\n\n"
            f"💼 *Role:* {m['title']}\n"
            f"🏢 *Company:* {m['company']}\n"
            f"🛠 *Skills Detected:* {m['skills']}\n"
            f"📬 *Contact / HR:* `{m['contact']}`\n"
            f"🔗 [Apply Directly]({m['url']})"
        )
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown", "disable_web_page_preview": True}
        )

# Save seen IDs to prevent future duplicate alerts
with open(SEEN_FILE, "w") as f:
    json.dump(list(seen_ids), f)
