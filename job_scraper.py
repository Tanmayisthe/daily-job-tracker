import os
import json
import re
import urllib.parse
import time
from datetime import datetime, timezone, timedelta
import requests
from bs4 import BeautifulSoup

# Configuration & Secrets
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
GSHEET_WEBHOOK_URL = os.getenv("GSHEET_WEBHOOK_URL")
SEEN_FILE = "seen_jobs.json"

# IST Time Helper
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
                timeout=10
            )
        except Exception as e:
            print(f"Telegram notification error: {e}")

# =========================================================
# 0. SEND SEARCH STARTED NOTIFICATION (IST)
# =========================================================
start_time_ist = get_current_ist_str()
start_msg = (
    f"🚀 *Job Search Started*\n\n"
    f"🕒 *Start Time:* {start_time_ist} IST\n"
    f"🔍 *Scanning:* ATS Boards (Greenhouse/Lever) & LinkedIn India\n"
    f"🎯 *Filter:* 1–3 Years Experience (Analytics & Founder's Office)\n\n"
    f"Hang tight, fetching fresh listings..."
)
send_telegram_msg(start_msg)

# =========================================================
# FILTERING CRITERIA
# =========================================================
REQUIRED_SKILLS = ["sql", "excel", "power bi", "powerbi", "tableau", "python", "stakeholder management"]

ALLOWED_EXP_PATTERNS = [
    r"\b1\s*[-to]+\s*3\s*(?:years?|yrs?|y)\b",
    r"\b1\s*[-to]+\s*2\s*(?:years?|yrs?|y)\b",
    r"\b2\s*[-to]+\s*3\s*(?:years?|yrs?|y)\b",
    r"(?<![0-9-])\b[123]\s+(?:years?|yrs?)\b",
    r"(?<![0-9-])\b[12]\+\s*(?:years?|yrs?|y)\b",
    r"\bjunior\b",
    r"\bassociate\b"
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
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

def evaluate_job(title, desc=""):
    title_lower = title.lower()
    text = f"{title} {desc}".lower()

    if any(re.search(pat, title_lower) for pat in EXCLUDE_TITLE_PATTERNS):
        return False, []

    if any(re.search(pat, text) for pat in EXCLUDE_EXP_PATTERNS):
        return False, []

    matched_skills = [s for s in REQUIRED_SKILLS if s in text]
    has_target_exp = any(re.search(pat, text) for pat in ALLOWED_EXP_PATTERNS)

    if (has_target_exp and len(matched_skills) >= 1) or len(matched_skills) >= 2:
        detected = matched_skills if matched_skills else ["SQL / Excel / Analytics"]
        return True, detected

    if any(role in title_lower for role in TARGET_ROLES):
        detected = matched_skills if matched_skills else ["SQL / Excel / Analytics (Role Match)"]
        return True, detected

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
            contact = emails[0] if emails else (phones[0] if phones else "Direct ATS Application Portal")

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
# 2. LINKEDIN MULTI-REGION ENGINE (1-3 YRS FOCUS)
# =========================================================
linkedin_searches = [
    # India Hubs
    {"keywords": "Data Analyst 1-3 years", "location": "India"},
    {"keywords": "Business Analyst 1-3 years", "location": "India"},
    {"keywords": "Founder Office", "location": "India"},
    {"keywords": "MIS Executive", "location": "India"},

    # Global / US / Remote Postings (Peak at Night IST)
    {"keywords": "Junior Data Analyst Remote", "location": "Worldwide"},
    {"keywords": "Associate Business Analyst Remote", "location": "Worldwide"},
    {"keywords": "Data Analyst 1-3 years", "location": "United States"},
    {"keywords": "Associate Analytics Remote", "location": "European Union"}
]

for item in linkedin_searches:
    encoded_q = urllib.parse.quote(item["keywords"])
    encoded_loc = urllib.parse.quote(item["location"])
    
    # Check fresh page 1 for each target market
    url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={encoded_q}&location={encoded_loc}&start=0"
    try:
        res = requests.get(url, headers=headers, timeout=12)
        if res.status_code != 200:
            continue

        soup = BeautifulSoup(res.text, "html.parser")
        cards = soup.find_all("li")
        if not cards:
            continue

        for card in cards:
            t_tag = card.find("h3", class_="base-search-card__title")
            c_tag = card.find("h4", class_="base-search-card__subtitle")
            l_tag = card.find("a", class_="base-card__full-link")
            loc_tag = card.find("span", class_="job-search-card__location")

            if not (t_tag and l_tag):
                continue

            job_title = t_tag.get_text(strip=True)
            jd_url = l_tag.get("href", "").split("?")[0]
            job_id = f"li_{jd_url.split('-')[-1]}" if "-" in jd_url else jd_url

            if job_id in seen_ids:
                continue

            is_valid, matched_skills = evaluate_job(job_title)
            if is_valid:
                matches.append({
                    "id": job_id,
                    "title": job_title,
                    "company": c_tag.get_text(strip=True) if c_tag else "Confidential",
                    "location": loc_tag.get_text(strip=True) if loc_tag else item["location"],
                    "skills": ", ".join(set(matched_skills)),
                    "jd_url": jd_url,
                    "apply_url": jd_url,
                    "contact": "Apply via LinkedIn"
                })
                seen_ids.add(job_id)

        time.sleep(1.5)  # Safe buffer to prevent rate-limiting across queries
    except Exception:
        continue

print(f"Total Matches Found: {len(matches)}")

# =========================================================
# 3. WRITE MATCHES TO GOOGLE SHEET
# =========================================================
if GSHEET_WEBHOOK_URL:
    for m in matches:
        try:
            requests.post(
                GSHEET_WEBHOOK_URL,
                json=m,
                headers={"Content-Type": "application/json"},
                allow_redirects=True,
                timeout=15
            )
        except Exception as e:
            print(f"GSheet write error: {e}")

# =========================================================
# 4. SEND INDIVIDUAL JOB CARDS TO TELEGRAM
# =========================================================
for m in matches[:25]:
    card_msg = (
        f"🎯 *New Job Alert (1-3 Yrs)*\n\n"
        f"💼 *Role:* {m['title']}\n"
        f"🏢 *Company:* {m['company']} ({m.get('location', 'Global')})\n"
        f"🛠 *Skills:* {m['skills']}\n"
        f"📬 *Contact / HR:* `{m['contact']}`\n\n"
        f"📄 [Job Description]({m['jd_url']})\n"
        f"🚀 [Apply Link]({m['apply_url']})"
    )
    send_telegram_msg(card_msg)

# =========================================================
# 5. SEND SEARCH ENDED NOTIFICATION (IST)
# =========================================================
end_time_ist = get_current_ist_str()

if matches:
    end_msg = (
        f"✅ *Job Search Ended*\n\n"
        f"🕒 *End Time:* {end_time_ist} IST\n"
        f"📊 *Fresh Listings Found:* {len(matches)}\n"
        f"📋 All listings added to today's date tab on Google Sheets."
    )
else:
    end_msg = (
        f"ℹ️ *Job Search Ended*\n\n"
        f"🕒 *End Time:* {end_time_ist} IST\n"
        f"🔍 *Status:* No new listings found matching 1–3 years experience in this scan."
    )

send_telegram_msg(end_msg)

# =========================================================
# 6. SAVE SEEN IDS
# =========================================================
with open(SEEN_FILE, "w") as f:
    json.dump(list(seen_ids), f)
