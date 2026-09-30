import os
import json
import re
import urllib.parse
import time
import requests
from bs4 import BeautifulSoup

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
GSHEET_WEBHOOK_URL = os.getenv("GSHEET_WEBHOOK_URL")
SEEN_FILE = "seen_jobs.json"

# Core Skills & Target Criteria
REQUIRED_SKILLS = ["sql", "excel", "power bi", "powerbi", "tableau", "python", "stakeholder management"]

EXPERIENCE_PATTERNS = [
    r"\b1\s*[-to]+\s*3\s*y", r"\b1\s*[-to]+\s*2\s*y", r"\b2\s*[-to]+\s*3\s*y",
    r"\b1\+\s*y", r"\b2\+\s*y", r"1\s*-\s*3\s*years", r"\bjunior\b", r"\bassociate\b"
]

EXCLUDE_PATTERNS = [
    r"\bsenior\b", r"\blead\b", r"\bmanager\b", r"\bprincipal\b",
    r"\bhead\b", r"\bdirector\b", r"[4-9]\+\s*y", r"[4-9]\s*[-to]+\s*\d+\s*y"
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

    # Discard senior / lead roles
    if any(re.search(pat, text) for pat in EXCLUDE_PATTERNS):
        return False, []

    matched_skills = [s for s in REQUIRED_SKILLS if s in text]

    # Rule 1: 2+ skills matched
    if len(matched_skills) >= 2:
        return True, matched_skills

    # Rule 2: Relevant Analyst or Founder's Office role title
    if any(role in title_lower for role in TARGET_ROLES):
        detected = matched_skills if matched_skills else ["SQL / Excel / Analytics (Role Match)"]
        return True, detected

    return False, []

# =========================================================
# 1. THE ORIGINAL ENGINE: DIRECT ATS FEEDS (High Yield)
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
            matches.append({
                "id": job_id,
                "title": title,
                "company": src["name"],
                "location": "Global / Remote",
                "skills": ", ".join(set(matched_skills)),
                "jd_url": target_url,
                "apply_url": target_url,
                "contact": "Direct ATS Application Portal"
            })
            seen_ids.add(job_id)

# =========================================================
# 2. LINKEDIN INDIA ENGINE
# =========================================================
linkedin_queries = [
    "Data Analyst India",
    "Business Analyst India",
    "MIS Executive India",
    "Founder Office India",
    "Associate Analyst Data Analytics India"
]

for query in linkedin_queries:
    encoded_q = urllib.parse.quote(query)
    for start_idx in [0, 25]:
        url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={encoded_q}&location=India&start={start_idx}"
        try:
            res = requests.get(url, headers=headers, timeout=12)
            if res.status_code != 200:
                continue

            soup = BeautifulSoup(res.text, "html.parser")
            cards = soup.find_all("li")
            if not cards:
                break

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
                        "location": loc_tag.get_text(strip=True) if loc_tag else "India",
                        "skills": ", ".join(set(matched_skills)),
                        "jd_url": jd_url,
                        "apply_url": jd_url,
                        "contact": "Apply via LinkedIn"
                    })
                    seen_ids.add(job_id)

            time.sleep(1)
        except Exception:
            continue

# =========================================================
# 3. DISPATCH ALL MATCHES TO GSHEET & TELEGRAM
# =========================================================
print(f"Total matching jobs found: {len(matches)}")

# A. Push ALL matches to Google Sheet (No slicing/truncation)
if GSHEET_WEBHOOK_URL:
    for m in matches:
        try:
            resp = requests.post(
                GSHEET_WEBHOOK_URL,
                json=m,
                headers={"Content-Type": "application/json"},
                allow_redirects=True,
                timeout=15
            )
            print(f"GSheet posted [{m['title']}]: HTTP {resp.status_code}")
        except Exception as e:
            print(f"Failed to post to GSheet: {e}")

# B. Send cards to Telegram + Final Run Notification
if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
    for m in matches[:20]:  # Top 20 cards sent as previews to avoid chat limits
        msg = (
            f"🎯 *New Job Alert*\n\n"
            f"💼 *Role:* {m['title']}\n"
            f"🏢 *Company:* {m['company']} ({m['location']})\n"
            f"🛠 *Skills:* {m['skills']}\n"
            f"📬 *Contact / HR:* `{m['contact']}`\n\n"
            f"📄 [View Job Description]({m['jd_url']})\n"
            f"🚀 [Apply Link]({m['apply_url']})"
        )
        try:
            requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown", "disable_web_page_preview": True},
                timeout=10
            )
        except Exception:
            pass

    now_ist = time.strftime("%Y-%m-%d %I:%M %p")
    summary_msg = (
        f"✅ *Job Scan Complete*\n\n"
        f"🕒 *Time:* {now_ist}\n"
        f"📊 *Total Jobs Added to Sheet:* {len(matches)}\n"
        f"📋 Complete list saved in today's date tab on Google Sheets."
    )
    requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": summary_msg, "parse_mode": "Markdown"}
    )

# 4. Save state
with open(SEEN_FILE, "w") as f:
    json.dump(list(seen_ids), f)
