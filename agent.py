import os
import json
import requests
from datetime import datetime
from openai import OpenAI

client = OpenAI(api_key=os.environ["LLM_API_KEY"])
APIFY_TOKEN = os.environ["APIFY_API_TOKEN"]
SEEN_FILE = "seen_jobs.json"
JOBS_JSON_FILE = "jobs.json"
README_FILE = "README.md"

def load_json(filepath, default):
    if os.path.exists(filepath):
        with open(filepath, "r") as f:
            return json.load(f)
    return default

def save_json(filepath, data):
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2)

def fetch_linkedin_jobs():
    url = f"https://apify.com{APIFY_TOKEN}"
    search_urls = [
        "https://linkedin.com",
        "https://linkedin.com"
    ]
    payload = {"urls": search_urls, "count": 25}
    response = requests.post(url, json=payload)
    response.raise_for_status()
    return response.json()

def process_jobs_with_ai(raw_jobs):
    condensed_jobs = [
        {
            "id": str(job.get("id") or job.get("jobUrl")),
            "title": job.get("title"),
            "company": job.get("companyName"),
            "location": job.get("location"),
            "url": job.get("jobUrl"),
            # Increased to 3500 chars so visa clauses at the bottom of JDs aren't cut off
            "description": (job.get("description") or "")[:3500] 
        }
        for job in raw_jobs
    ]

    prompt = f"""
    You are an expert technical career assistant. Review these LinkedIn job listings for Program Manager roles in Portland, OR or Remote (US).
    
    1. KEEP roles focused on: Technical Program Management (TPM), Software/Hardware Engineering, Semiconductor, Cloud/IT, Enterprise Systems (ERP/Supply Chain), or Product Operations.
    2. DISCARD roles focused on: Construction, Healthcare/Clinical nursing, Non-profit social work, or pure Sales/Marketing.
    3. Analyze the full description for Visa / Work Authorization requirements:
       - "Sponsors Visa" (if H-1B, TN, O-1, or general visa sponsorship is explicitly offered)
       - "No Sponsorship" (if it states "unable to sponsor", "no visa sponsorship", "must be authorized without sponsorship", or "US Citizen / Green Card required")
       - "Not Mentioned" (if nothing is stated)
    4. Return a JSON object with a single key `"jobs"` containing a list of objects with exact keys:
       - "role": string
       - "company": string
       - "location": string
       - "work_mode": "Remote" or "Hybrid/On-site (Portland)"
       - "visa_status": "Sponsors Visa" | "No Sponsorship" | "Not Mentioned"
       - "summary": string (Key focus & tech stack, under 15 words)
       - "url": string

    Jobs to evaluate:
    {json.dumps(condensed_jobs)}
    """
    
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1
    )
    data = json.loads(response.choices.message.content)
    return data.get("jobs", [])

def update_files(new_structured_jobs):
    if not new_structured_jobs:
        print("No qualifying jobs found today.")
        return

    today = datetime.now().strftime("%Y-%m-%d")
    
    # 1. Update jobs.json (prepend newest jobs to top)
    existing_jobs = load_json(JOBS_JSON_FILE, [])
    for job in new_structured_jobs:
        job["date_added"] = today
    updated_jobs = new_structured_jobs + existing_jobs
    save_json(JOBS_JSON_FILE, updated_jobs)

    # 2. Update README.md
    if not os.path.exists(README_FILE):
        with open(README_FILE, "w") as f:
            f.write("# Portland & Remote Program Manager Jobs\n\n")
            f.write("| Date | Role | Company | Location | Work Mode | Visa Status | Key Focus & Tech Stack | Link |\n")
            f.write("|---|---|---|---|---|---|---|---|\n")
            
    rows = []
    for j in new_structured_jobs:
        visa_badge = {
            "Sponsors Visa": "✅ Sponsors Visa",
            "No Sponsorship": "❌ No Sponsorship",
            "Not Mentioned": "⚪ Not Mentioned"
        }.get(j["visa_status"], j["visa_status"])
        
        rows.append(
            f"| {today} | {j['role']} | {j['company']} | {j['location']} | {j['work_mode']} | {visa_badge} | {j['summary']} | [Apply]({j['url']}) |"
        )
        
    with open(README_FILE, "a") as f:
        f.write("\n".join(rows) + "\n")
    print(f"Added {len(rows)} jobs to README.md and jobs.json.")

if __name__ == "__main__":
    seen_ids = set(load_json(SEEN_FILE, []))
    raw_jobs = fetch_linkedin_jobs()
    
    new_jobs = []
    for job in raw_jobs:
        job_id = str(job.get("id") or job.get("jobUrl"))
        if job_id and job_id not in seen_ids:
            new_jobs.append(job)
            seen_ids.add(job_id)

    print(f"Fetched {len(raw_jobs)} total jobs; {len(new_jobs)} are new.")
    
    if new_jobs:
        structured_jobs = process_jobs_with_ai(new_jobs)
        update_files(structured_jobs)
        save_json(SEEN_FILE, list(seen_ids))
