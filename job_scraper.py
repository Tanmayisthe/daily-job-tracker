import os
import json
import re
import urllib.parse
import time
from datetime import datetime, timezone, timedelta
import requests
from bs4 import BeautifulSoup

# =========================================================
# CONFIGURATION & ENVIRONMENT SECRETS
# =========================================================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
GSHEET_WEBHOOK_URL = os.getenv("GSHEET_WEBHOOK_URL")
SEEN_FILE = "seen_jobs.json"

# IST Timezone (+5:30)
IST_ZONE = timezone(timedelta(hours=5, minutes=30))

def get_current_ist_str():
    return datetime.now(IST_ZONE).strftime("%Y-%m-%d %I:%M %p")

def send_telegram_msg(text):
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        try:
            requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "text": text,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": True
                },
                timeout=12
            )
        except Exception as e:
            print(f"Telegram notification error: {e}")

# =========================================================
# 0. DISPATCH SEARCH STARTED NOTIFICATION (IST)
# =========================================================
start_time_ist = get_current_ist_str()
start_msg = (
    f"🚀 *Job Search Started*\n\n"
    f"🕒 *Start Time:* {start_time_ist} IST\n"
    f"🔍 *Scanning:* Global ATS Boards (Greenhouse/Lever) & LinkedIn\n"
    f"🎯 *Filter:* 1–3 Years Experience (Requires: SQL, Excel, BI, or Python)\n\n"
    f"Fetching real-time listings..."
)
send_telegram_msg(start_msg)

# =========================================================
# FILTERING LOGIC
# =========================================================
REQUIRED_SKILLS = [
    "sql", "excel", "power bi", "powerbi", "tableau", 
    "python", "stakeholder management"
]

EXCLUDE_TITLE_PATTERNS = [
    r"\bsenior\b", r"\bsr\.?\b", r"\blead\b", r"\bprincipal\b", 
    r"\bstaff\b", r"\bdirector\b", r"\bvp\b", r"\bhead of\b"
]

EXCLUDE_EXP_PATTERNS = [
    r"\b[4-9]\+\s*(?:years?|yrs?|y)\b",
    r"\b[4-9]\s*[-to]+\s*\d+\s*(?:years?|yrs?|y)\b",
    r"\b1[0-9]\+\s*(?:years?|yrs?|y)\b",
    r"(?<![0-9-])\b[4-9]\s+(?:years?|yrs?)\b"
]

TARGET_ROLES = [
    "data analyst", "business analyst", "mis executive", "mis analyst",
    "founder office", "founder's office", "associate analyst", "analytics",
    "bi analyst", "reporting analyst", "operations analyst"
]

seen_ids = set()
if os.path.exists(SEEN_FILE):
    try:
        with open(SEEN_FILE, "r") as f:
            seen_ids = set(json.load(f))
    except Exception:
        seen_ids = set()

matches = []
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

def evaluate_job(title, desc=""):
    title_lower = title.lower()
    text = f"{title} {desc}".lower()

    # 1. Reject senior/lead/director roles
    if any(re.search(pat, title_lower) for pat in EXCLUDE_TITLE_PATTERNS):
        return False, []

    # 2. Reject jobs explicitly demanding 4+ years
    if any(re.search(pat, text) for pat in EXCLUDE_EXP_PATTERNS):
        return False, []

    # 3. Detect matching technical skills
    matched_skills = [s for s in REQUIRED_SKILLS if s in text]

    # Universal Rule:
    # Must have AT LEAST 1 required skill (even if the role title is a target role).
    # If it is NOT in target roles, having at least 1 required skill will still capture it.
    if len(matched_skills) >= 1:
        # Normalize skill casing for display
        clean_skills = [s.title() if s != "sql" else "SQL" for s in matched_skills]
        return True, clean_skills

    # Zero skills found -> discard
    return False, []

# =========================================================
# 1. ATS BOARDS (Greenhouse & Lever)
# =========================================================
ATS_SOURCES = [
    {"type": "greenhouse", "board": "celonis", "name": "Celonis"},
    {"type": "greenhouse", "board": "deliveryhero", "name": "Delivery Hero"},
    {"type": "greenhouse", "board": "personio", "name": "Personio"},
    {"type": "greenhouse", "board": "getyourguide", "name": "GetYourGuide"},
    {"type": "lever", "board": "n26", "name": "N26"},
    {"type": "lever", "board": "revolut", "name": "Revolut"}
]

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

        is_valid, matched_skills = evaluate_job(title, desc)
        if is_valid:
            target_url = job.get("absolute_url") or job.get("hostedUrl") or ""
            emails = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', desc)
            phones = re.findall(r'(?:\+91|0)?[6-9]\d{9}', desc)
            contact = emails[0] if emails else (phones[0] if phones else "Direct ATS Portal")

            matches.append({
                "id": job_id,
                "title": title,
                "company": src["name"],
                "location": "Global / Remote",
                "skills": ", ".join(set(matched_skills)),
                "jd_url": target_url,
                "apply_url": target_url,
                "contact": contact
            })
            seen_ids.add(job_id)

# =========================================================
# 2. LINKEDIN SEARCHES (India & Global / Remote)
# =========================================================
linkedin_searches = [
    # India Core Queries
    {"keywords": "Data Analyst 1-3 years", "location": "India"},
    {"keywords": "Business Analyst 1-3 years", "location": "India"},
    {"keywords": "Founder Office", "location": "India"},
    {"keywords": "MIS Executive", "location": "India"},

    # Global / Remote Roles
    {"keywords": "Junior Data Analyst Remote", "location": "Worldwide"},
    {"keywords": "Associate Business Analyst Remote", "location": "Worldwide"},
    {"keywords": "Data Analyst 1-3 years", "location": "United States"}
]

for item in linkedin_searches:
    encoded_q = urllib.parse.quote(item["keywords"])
    encoded_loc = urllib.parse.quote(item["location"])
    
    url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={encoded_q}&location={encoded_loc}&start=0"
    try:
        res = requests.get(url, headers=headers, timeout=12
