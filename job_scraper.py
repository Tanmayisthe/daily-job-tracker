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

CORE_SKILLS = ["sql", "excel", "power bi", "powerbi", "tableau", "python", "stakeholder management"]

ALLOWED_EXP_PATTERNS = [
    r"\b1\s*[-to]+\s*3\s*y", r"\b1\s*[-to]+\s*2\s*y", r"\b2\s*[-to]+\s*3\s*y",
    r"\b1\+\s*y", r"\b2\+\s*y", r"1\s*-\s*3\s*years", r"\bjunior\b", r"\bassociate\b"
]

EXCLUDE_PATTERNS = [
    r"\bsenior\b", r"\blead\b", r"\bmanager\b", r"\bprincipal\b",
    r"\bhead\b", r"\bdirector\b", r"[4-9]\+\s*y", r"[4-9]\s*[-to]+\s*\d+\s*y"
]

# Load seen jobs history to prevent duplicates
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

def evaluate_job(title, desc):
    text = f"{title} {desc}".lower()
    # Drop senior/lead/manager listings
    if any(re.search(pat, text) for pat in EXCLUDE_PATTERNS):
        return False, []
    
    matched_skills = [s for s in CORE_SKILLS if s in text]
    # Check if role matches 1-3 yrs or is a relevant analyst/founder's office role
    has_exp = any(re.search(pat, text) for pat in ALLOWED_EXP_PATTERNS)
    
    if len(matched_skills) >= 2 or (("founder" in text or "analyst" in text) and len(matched_skills) >= 1):
        return True, matched_skills
    return False, []

# 1. Fetch from LinkedIn India (Fresh 24h only: f_TPR=r86400)
search_queries = [
    "Data Analyst India", "Business Analyst India", "MIS Executive India",
    "Founder Office India", "Associate Analyst Data Analytics India"
]

for query in search_queries:
    encoded_q = urllib.parse.quote(query)
    url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={encoded_q}&location=India&f_TPR=r86400&start=0"
    try:
        res = requests.get(url, headers=headers, timeout=12)
        if res.status_code != 200:
            continue
        soup = BeautifulSoup(res.text, "html.parser")
        for card in soup.find_all("li"):
            t_tag = card.find("h3", class_="base-search-card__title")
            c_tag = card.find("h4", class_="base-search-card__subtitle")
            l_tag = card.find("a", class_="base-card__full-link")
            loc_tag = card.find("span", class_="job-search-card__location")
            if not (t_tag and l_tag):
                continue

            job_title = t_tag.get_text(strip=True)
            jd_url = l_tag.get("href", "").split("?")[0]
            job_id = f"li_{jd_url.split('-')[-1]}" if "-" in jd_url else jd_url
            
            # Skip duplicates immediately
            if job_id in seen_ids:
                continue

            desc_text = ""
            apply_url = jd_url
            try:
                raw_id = jd_url.split("/")[-1]
                detail_res = requests.get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{raw_id}", headers=headers, timeout=8)
                
                # Verify listing is still live (skip expired/closed posts)
                if detail_res.status_code != 200:
                    continue

                d_soup = BeautifulSoup(detail_res.text, "html.parser")
                d_div = d_soup.find("div", class_="show-more-less-html__markup")
                if d_div:
                    desc_text = d_div.get_text(separator=" ", strip=True)
                apply_btn = d_soup.find("a", class_="apply-button")
                if apply_btn and apply_btn.get("href"):
                    apply_url = apply_btn.get("href")
            except Exception:
                pass

            is_valid, matched_skills = evaluate_job(job_title, desc_text)
            if is_valid:
                emails = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', desc_text)
                phones = re.findall(r'(?:\+91|0)?[6-9]\d{9}', desc_text)
                contact = emails[0] if emails else (phones[0] if phones else "Apply via Job Link")

                matches.append({
                    "id": job_id,
                    "title": job_title,
                    "company": c_tag.get_text(strip=True) if c_tag else "Confidential",
                    "location": loc_tag.get_text(strip=True) if loc_tag else "India",
                    "skills": ", ".join(set(matched_skills)),
                    "jd_url": jd_url,
                    "apply_url": apply_url,
                    "contact": contact
                })
                seen_ids.add(job_id)
        time.sleep(1)
    except Exception:
        continue

# 2. Fetch from Direct ATS Feeds (Greenhouse & Lever)
ATS_SOURCES = [
    {"type": "greenhouse", "board": "celonis", "name": "Celonis"},
    {"type": "greenhouse", "board": "deliveryhero", "name": "Delivery Hero"},
    {"type": "greenhouse", "board": "personio", "name": "Personio"},
    {"type": "lever", "board": "n26", "name": "N26"}
]

for src in ATS_SOURCES:
    try:
        url = f"https://boards-api.greenhouse.io/v1/boards/{src['board']}/jobs?content=true" if src["type"] == "greenhouse" else f"https://api.lever.co/v0/postings/{src['board']}?mode=json"
        res = requests.get(url, timeout=10)
        jobs = res.json().get("jobs", []) if src["type"] == "greenhouse" else res.json()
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
    except Exception:
        continue

# 3. Deliver to Telegram & Google Sheet
print(f"Total matching jobs found: {len(matches)}")

for m in matches[:15]:
    # A. Send to Telegram
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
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
        except Exception as e:
            print(f"Telegram error: {e}")

    # B. Send to Google Sheet with redirect handling
    if GSHEET_WEBHOOK_URL:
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

# 4. Save seen IDs so they will never be sent again
with open(SEEN_FILE, "w") as f:
    json.dump(list(seen_ids), f)
