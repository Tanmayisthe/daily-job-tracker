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
    f"🚀 *Comprehensive Job Scan Started*\n\n"
    f"🕒 *Start Time:* {start_time_ist} IST\n"
    f"🌐 *Coverage:* LinkedIn (India + Global Remote), Ashby/Greenhouse/Lever Boards & RemoteOK\n"
    f"🎯 *Filter:* 1–3 Years Experience (Analytics / Founder's Office)\n"
    f"🛂 *Abroad Policy:* Strict Visa Sponsorship / Relocation requirement enforced.\n\n"
    f"Running scan across all platforms..."
)
send_telegram_msg(start_msg)

# =========================================================
# FILTERING ENGINE
# =========================================================
SKILL_MAP = {
    "sql": r"\bsql\b",
    "excel": r"\bexcel\b",
    "power bi": r"\bpower\s*bi\b",
    "tableau": r"\btableau\b",
    "python": r"\bpython\b",
    "stakeholder management": r"\bstakeholder\s+management\b"
}

TARGET_ROLES = [
    "data analyst", "business analyst", "mis executive", "mis analyst",
    "founder office", "founder's office", "associate analyst", "analytics",
    "bi analyst", "reporting analyst", "operations analyst", "decision analytics"
]

EXCLUDE_TITLE_PATTERNS = [
    r"\bsenior\b", r"\bsr\.?\b", r"\blead\b", r"\bprincipal\b", 
    r"\bstaff\b", r"\bdirector\b", r"\bvp\b", r"\bhead of\b",
    r"\bsoftware engineer\b", r"\bbackend\b", r"\bfrontend\b", 
    r"\bfull[\s-]?stack\b", r"\bdevops\b", r"\barchitect\b",
    r"\bjava\b", r"\bswe\b", r"\bsde\b"
]

EXCLUDE_TECH_PATTERNS = [
    r"\bhibernate\b", r"\bspring boot\b", r"\bspring framework\b",
    r"\bmicroservices\b", r"\bkubernetes\b", r"\bdocker\b",
    r"\bci/cd\b", r"\bgolang\b", r"\brust\b", r"\bc\+\+\b",
    r"\bjava developer\b"
]

EXCLUDE_EXP_PATTERNS = [
    r"\b[3-9]\s*[-to]+\s*[5-9]\s*(?:years?|yrs?|y)\b",
    r"\b[4-9]\+\s*(?:years?|yrs?|y)\b",
    r"\b[4-9]\s*[-to]+\s*\d+\s*(?:years?|yrs?|y)\b",
    r"\b1[0-9]\+\s*(?:years?|yrs?|y)\b",
    r"(?<![0-9-])\b[4-9]\s+(?:years?|yrs?)\b"
]

# Visa Sponsorship Check for International Openings
SPONSORSHIP_POSITIVE_PATTERNS = [
    r"\bvisa\s+sponsorship\b",
    r"\bvisa\s+support\b",
    r"\brelocation\s+(?:support|package|assistance)\b",
    r"\bwork\s+permit\s+sponsorship\b",
    r"\bsponsor(?:ed|ing)?\s+(?:a\s+)?visa\b",
    r"\bwe\s+offer\s+visa\b"
]

SPONSORSHIP_NEGATIVE_PATTERNS = [
    r"\bno\s+visa\s+sponsorship\b",
    r"\bunable\s+to\s+sponsor\b",
    r"\bcannot\s+sponsor\b",
    r"\bwithout\s+(?:any\s+)?(?:visa\s+)?sponsorship\b",
    r"\bnot\s+providing\s+sponsorship\b",
    r"\bdoes\s+not\s+offer\s+sponsorship\b",
    r"\bno\s+relocation\b"
]

def is_abroad(location):
    loc_lower = location.lower()
    if any(k in loc_lower for k in ["india", "bengaluru", "bangalore", "mumbai", "delhi", "gurugram", "gurgaon", "hyderabad", "pune", "noida", "chennai"]):
        return False
    return True

def evaluate_job(title, desc="", location="India"):
    title_lower = title.lower()
    text = f"{title} {desc}".lower()

    # 1. Title Seniority / SDE Filter
    if any(re.search(pat, title_lower) for pat in EXCLUDE_TITLE_PATTERNS):
        return False, [], ""

    # 2. SWE Frameworks Filter
    if any(re.search(pat, text) for pat in EXCLUDE_TECH_PATTERNS):
        return False, [], ""

    # 3. High Experience Filter (3-6 yrs, 4+ yrs)
    if any(re.search(pat, text) for pat in EXCLUDE_EXP_PATTERNS):
        return False, [], ""

    # 4. Abroad Visa Sponsorship Rule
    abroad_flag = is_abroad(location)
    sponsorship_status = "Domestic / Remote"
    if abroad_flag:
        # Check negative rejection first
        if any(re.search(pat, text) for pat in SPONSORSHIP_NEGATIVE_PATTERNS):
            return False, [], ""
        # Check positive confirmation
        has_sponsorship = any(re.search(pat, text) for pat in SPONSORSHIP_POSITIVE_PATTERNS)
        if not has_sponsorship:
            return False, [], ""
        sponsorship_status = "✅ Verified Visa Sponsorship / Relocation"

    # 5. Extract Skills
    matched_skills = []
    for skill_name, pattern in SKILL_MAP.items():
        if re.search(pattern, text):
            label = "SQL" if skill_name == "sql" else skill_name.title()
            matched_skills.append(label)

    # 6. Target Role vs Other Roles
    is_target_role = any(role in title_lower for role in TARGET_ROLES)
    if is_target_role:
        clean_skills = matched_skills if matched_skills else ["Analytics / Business Tools"]
        return True, clean_skills, sponsorship_status

    if len(matched_skills) >= 1:
        return True, matched_skills, sponsorship_status

    return False, [], ""

seen_ids = set()
if os.path.exists(SEEN_FILE):
    try:
        with open(SEEN_FILE, "r") as f:
            seen_ids = set(json.load(f))
    except Exception:
        seen_ids = set()

matches = []
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

# =========================================================
# 1. EXPANDED ATS BOARDS (Ashby, Greenhouse & Lever)
# Includes Indian Tech Unicorns & Top Global Firms
# =========================================================
ATS_SOURCES = [
    # Top Indian Startups & Scaleups
    {"type": "greenhouse", "board": "razorpay", "name": "Razorpay"},
    {"type": "greenhouse", "board": "inmobi", "name": "InMobi"},
    {"type": "lever", "board": "postman", "name": "Postman"},
    {"type": "greenhouse", "board": "browserstack", "name": "BrowserStack"},
    {"type": "greenhouse", "board": "meesho", "name": "Meesho"},
    {"type": "greenhouse", "board": "clevertap", "name": "CleverTap"},
    {"type": "lever", "board": "cred", "name": "CRED"},
    {"type": "greenhouse", "board": "urbancompany", "name": "Urban Company"},
    # Global Tech with Relocation/Sponsorship Track Record
    {"type": "greenhouse", "board": "celonis", "name": "Celonis"},
    {"type": "greenhouse", "board": "deliveryhero", "name": "Delivery Hero"},
    {"type": "greenhouse", "board": "personio", "name": "Personio"},
    {"type": "greenhouse", "board": "getyourguide", "name": "GetYourGuide"},
    {"type": "lever", "board": "revolut", "name": "Revolut"},
    {"type": "lever", "board": "n26", "name": "N26"},
    {"type": "greenhouse", "board": "bookingcom", "name": "Booking.com"}
]

print("Scanning ATS Portals...")
for src in ATS_SOURCES:
    try:
        if src["type"] == "greenhouse":
            url = f"https://boards-api.greenhouse.io/v1/boards/{src['board']}/jobs?content=true"
            res = requests.get(url, timeout=12)
            jobs = res.json().get("jobs", []) if res.status_code == 200 else []
        elif src["type"] == "lever":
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
        loc_str = ""
        if src["type"] == "greenhouse":
            loc_str = (job.get("location") or {}).get("name", "Global / Remote")
        else:
            loc_str = (job.get("categories") or {}).get("location", "Global / Remote")

        is_valid, matched_skills, sponsor_note = evaluate_job(title, desc, location=loc_str)
        if is_valid:
            target_url = job.get("absolute_url") or job.get("hostedUrl") or ""
            emails = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', desc)
            phones = re.findall(r'(?:\+91|0)?[6-9]\d{9}', desc)
            contact = emails[0] if emails else (phones[0] if phones else "Direct ATS Portal")

            matches.append({
                "id": job_id,
                "title": title,
                "company": src["name"],
                "location": loc_str,
                "skills": ", ".join(matched_skills),
                "sponsorship": sponsor_note,
                "jd_url": target_url,
                "apply_url": target_url,
                "contact": contact
            })
            seen_ids.add(job_id)

# =========================================================
# 2. REMOTE AGGREGATORS (RemoteOK Public Stream)
# =========================================================
try:
    print("Scanning RemoteOK...")
    res = requests.get("https://remoteok.com/api", headers=headers, timeout=12)
    if res.status_code == 200:
        remote_jobs = res.json()[1:]  # First item is meta
        for rj in remote_jobs:
            job_id = f"rok_{rj.get('id')}"
            if job_id in seen_ids:
                continue
            title = rj.get("position", "")
            desc = rj.get("description", "")
            loc = rj.get("location") or "Worldwide / Remote"
            
            is_valid, matched_skills, sponsor_note = evaluate_job(title, desc, location=loc)
            if is_valid:
                matches.append({
                    "id": job_id,
                    "title": title,
                    "company": rj.get("company", "Remote Company"),
                    "location": loc,
                    "skills": ", ".join(matched_skills),
                    "sponsorship": sponsor_note,
                    "jd_url": rj.get("url", ""),
                    "apply_url": rj.get("url", ""),
                    "contact": "Apply via RemoteOK"
                })
                seen_ids.add(job_id)
except Exception as e:
    print(f"RemoteOK scan error: {e}")

# =========================================================
# 3. LINKEDIN GUEST ENGINE (Multi-Page Deep Scan)
# =========================================================
linkedin_searches = [
    # India Primary Roles
    {"keywords": "Data Analyst 1-3 years", "location": "India"},
    {"keywords": "Business Analyst 1-3 years", "location": "India"},
    {"keywords": "Founder Office", "location": "India"},
    {"keywords": "MIS Executive", "location": "India"},
    {"keywords": "Junior Business Analyst", "location": "India"},
    
    # Global Remote Roles (Open to India without visa barriers)
    {"keywords": "Junior Data Analyst Remote", "location": "Worldwide"},
    {"keywords": "Associate Business Analyst Remote", "location": "Worldwide"}
]

print("Scanning LinkedIn guest portal...")
for item in linkedin_searches:
    encoded_q = urllib.parse.quote(item["keywords"])
    encoded_loc = urllib.parse.quote(item["location"])
    
    # Deep scan: Pages 1 and 2 (0 and 25)
    for start_idx in [0, 25]:
        url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={encoded_q}&location={encoded_loc}&start={start_idx}"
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

                card_text = card.get_text(separator=" ", strip=True)
                loc_val = loc_tag.get_text(strip=True) if loc_tag else item["location"]
                
                is_valid, matched_skills, sponsor_note = evaluate_job(job_title, card_text, location=loc_val)

                if is_valid:
                    matches.append({
                        "id": job_id,
                        "title": job_title,
                        "company": c_tag.get_text(strip=True) if c_tag else "Confidential",
                        "location": loc_val,
                        "skills": ", ".join(matched_skills),
                        "sponsorship": sponsor_note,
                        "jd_url": jd_url,
                        "apply_url": jd_url,
                        "contact": "Apply via LinkedIn"
                    })
                    seen_ids.add(job_id)

            time.sleep(1.2)
        except Exception:
            continue

print(f"Total Matches Found: {len(matches)}")

# =========================================================
# 4. WRITE MATCHES TO GOOGLE SHEET
# =========================================================
if GSHEET_WEBHOOK_URL:
    for m in matches:
        try:
            res = requests.post(
                GSHEET_WEBHOOK_URL,
                json=m,
                headers={"Content-Type": "application/json"},
                allow_redirects=True,
                timeout=15
            )
            print(f"GSheet write [{m['title'][:25]}]: HTTP {res.status_code}")
        except Exception as e:
            print(f"GSheet write error: {e}")
else:
    print("WARNING: GSHEET_WEBHOOK_URL is not set!")

# =========================================================
# 5. SEND INDIVIDUAL JOB CARDS TO TELEGRAM
# =========================================================
for m in matches[:35]:
    card_msg = (
        f"🎯 *New Job Alert (1-3 Yrs)*\n\n"
        f"💼 *Role:* {m['title']}\n"
        f"🏢 *Company:* {m['company']}\n"
        f"📍 *Location:* {m['location']}\n"
        f"🛠 *Skills:* {m['skills']}\n"
        f"🛂 *Visa Status:* {m['sponsorship']}\n"
        f"📬 *Contact / HR:* `{m['contact']}`\n\n"
        f"📄 [Job Description]({m['jd_url']})\n"
        f"🚀 [Apply Link]({m['apply_url']})"
    )
    send_telegram_msg(card_msg)

# =========================================================
# 6. DISPATCH SEARCH ENDED NOTIFICATION (IST)
# =========================================================
end_time_ist = get_current_ist_str()

if matches:
    end_msg = (
        f"✅ *Job Search Completed*\n\n"
        f"🕒 *End Time:* {end_time_ist} IST\n"
        f"📊 *Fresh Listings Found:* {len(matches)}\n"
        f"📋 All listings added to today's date tab on Google Sheets."
    )
else:
    end_msg = (
        f"ℹ️ *Job Search Completed*\n\n"
        f"🕒 *End Time:* {end_time_ist} IST\n"
        f"🔍 *Status:* No new 1–3 yr listings found across portals in this cycle."
    )

send_telegram_msg(end_msg)

# =========================================================
# 7. PERSIST SEEN IDS
# =========================================================
with open(SEEN_FILE, "w") as f:
    json.dump(list(seen_ids), f)
