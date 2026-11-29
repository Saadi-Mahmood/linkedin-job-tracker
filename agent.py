import os
import json
import requests
from datetime import datetime
from openai import OpenAI

# Initialize OpenAI client
client = OpenAI(api_key=os.environ["LLM_API_KEY"])
APIFY_TOKEN = os.environ["APIFY_API_TOKEN"]
SEEN_FILE = "seen_jobs.json"
README_FILE = "README.md"

# 1. Load previously seen Job IDs to prevent duplicates
def load_seen_jobs():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()

def save_seen_jobs(seen_ids):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen_ids), f, indent=2)

# 2. Fetch Jobs via Apify LinkedIn Scraper (Portland OR + Remote US)
def fetch_linkedin_jobs():
    url = f"https://apify.com{APIFY_TOKEN}"
    
    # f_TPR=r86400 = Past 24 hours | f_WT=2 = Remote
    search_urls = [
        "https://linkedin.com",
        "https://linkedin.com"
    ]
    
    payload = {
        "urls": search_urls,
        "count": 25 # Pulls up to 25 jobs across both searches
    }
    
    response = requests.post(url, json=payload)
    response.raise_for_status()
    return response.json()

# 3. Use OpenAI to Filter & Format
def process_jobs_with_ai(raw_jobs):
    # Strip down payload to essential fields to save tokens and improve accuracy
    condensed_jobs = [
        {
            "id": job.get("id") or job.get("jobUrl"),
            "title": job.get("title"),
            "company": job.get("companyName"),
            "location": job.get("location"),
            "url": job.get("jobUrl"),
            "description": (job.get("description") or "")[:1500] # First 1500 chars
        }
        for job in raw_jobs
    ]

    prompt = f"""
    You are an expert technical career assistant. Review the following LinkedIn job listings for Program Manager roles in Portland, OR or Remote (US).
    
    1. KEEP roles focused on: Technical Program Management (TPM), Software/Hardware Engineering, Semiconductor, Cloud/IT, Enterprise Systems (ERP/Supply Chain), or Product Operations.
    2. DISCARD roles focused on: Construction, Healthcare/Clinical nursing, Non-profit social work, or pure Sales/Marketing.
    3. Format the qualifying jobs as a Markdown table with exact columns:

       | Role | Company | Location | Work Mode | Key Focus & Tech Stack | Link |
    4. For 'Work Mode', specify Hybrid/On-site (Portland) or Remote.
    5. Keep 'Key Focus & Tech Stack' concise (under 15 words).
    6. Format 'Link' as `[Apply](url)`.
    7. Return ONLY the Markdown table rows (no headers, no conversational text). If no jobs qualify, return "NONE".

    Jobs to evaluate:
    {json.dumps(condensed_jobs)}
    """
    
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1
    )
    return response.choices.message.content.strip()

# 4. Update GitHub Markdown File
def update_markdown(formatted_rows):
    if not formatted_rows or formatted_rows == "NONE":
        print("No matching jobs found today.")
        return

    today = datetime.now().strftime("%Y-%m-%d")
    
    if not os.path.exists(README_FILE):
        with open(README_FILE, "w") as f:
            f.write("# Portland & Remote Program Manager Jobs\n\n")
            f.write("| Date Added | Role | Company | Location | Work Mode | Key Focus & Tech Stack | Link |\n")
            f.write("|---|---|---|---|---|---|---|\n")
            
    lines = [f"| {today} {row}" for row in formatted_rows.split("\n") if row.startswith("|")]
    
    if lines:
        with open(README_FILE, "a") as f:
            f.write("\n".join(lines) + "\n")
        print(f"Added {len(lines)} new jobs to {README_FILE}.")

if __name__ == "__main__":
    seen_ids = load_seen_jobs()
    raw_jobs = fetch_linkedin_jobs()
    
    # Filter out already-seen jobs before sending to OpenAI
    new_jobs = []
    for job in raw_jobs:
        job_id = str(job.get("id") or job.get("jobUrl"))
        if job_id and job_id not in seen_ids:
            new_jobs.append(job)
            seen_ids.add(job_id)

    print(f"Fetched {len(raw_jobs)} total jobs; {len(new_jobs)} are new.")
    
    if new_jobs:
        markdown_rows = process_jobs_with_ai(new_jobs)
        update_markdown(markdown_rows)
        save_seen_jobs(seen_ids)
