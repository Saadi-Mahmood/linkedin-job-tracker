import os
import time
import json
import requests
from datetime import datetime
from urllib.parse import urlencode, urlunparse
from openai import OpenAI

client = OpenAI(api_key=os.environ["LLM_API_KEY"].strip())
APIFY_TOKEN = os.environ["APIFY_API_TOKEN"].strip()
SEEN_FILE = "seen_jobs.json"
JOBS_JSON_FILE = "jobs.json"
README_FILE = "README.md"

ACTOR_ID = "curious_coder~linkedin-jobs-scraper"

def build_url(host_parts, path, query=""):
    return urlunparse(("https", ".".join(host_parts), path, "", query, ""))

def load_json(filepath, default):
    if os.path.exists(filepath):
        with open(filepath, "r") as f:
            content = f.read().strip()
            return json.loads(content) if content else default
    return default

def save_json(filepath, data):
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2)

def fetch_linkedin_jobs():
    # 1. Start the Apify Actor asynchronously
    run_url = build_url(["api", "apify", "com"], f"/v2/acts/{ACTOR_ID}/runs", f"token={APIFY_TOKEN}")
    
    portland_query = urlencode({
        "keywords": "Program Manager",
        "location": "Portland, Oregon, United States",
        "f_TPR": "r86400"
    })
    remote_query = urlencode({
        "keywords": "Technical Program Manager",
        "location": "United States",
        "f_WT": "2",
        "f_TPR": "r86400"
    })
    
    search_urls = [
        build_url(["www", "linkedin", "com"], "/jobs/search/", portland_query),
        build_url(["www", "linkedin", "com"], "/jobs/search/", remote_query)
    ]
    payload = {"urls": search_urls, "count": 25}

    print(f"Starting Apify actor: {ACTOR_ID}...")
    res = requests.post(run_url, json=payload)
    
    if res.status_code != 201:
        raise RuntimeError(f"Apify start failed (HTTP {res.status_code}): {res.text[:500]}")

    run_data = res.json()["data"]
    run_id = run_data["id"]
    dataset_id = run_data["defaultDatasetId"]
    print(f"Run started (ID: {run_id}). Waiting for completion...")

    # 2. Poll until the scraper finishes
    status_url = build_url(["api", "apify", "com"], f"/v2/actor-runs/{run_id}", f"token={APIFY_TOKEN}")
    for _ in range(36):
        time.sleep(5)
        status_res = requests.get(status_url).json()
        status = status_res["data"]["status"]
        print(f"Scraper status: {status}")
        if status == "SUCCEEDED":
            break
        elif status in ("FAILED", "ABORTED", "TIMED-OUT"):
            raise RuntimeError(f"Apify run ended with status: {status}")
    else:
        raise TimeoutError("Apify run took longer than 3 minutes.")

    # 3. Fetch the results from the dataset
    items_url = build_url(["api", "apify", "com"], f"/v2/datasets/{dataset_id}/items", f"token={APIFY_TOKEN}")
    items_res = requests.get(items_url)
    
    if not items_res.text.strip():
        print("Warning: Dataset response was empty.")
        return []
        
    return items_res.json()

def process_jobs_with_ai(raw_jobs):
    condensed_jobs = [
        {
            "id": str(job.get("id") or job.get("jobUrl")),
            "title": job.get("title"),
            "company": job.get("companyName"),
            "location": job.get("location"),
            "url": job.get("jobUrl"),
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
    data = json.loads(response.choices[0].message.content)
    return data.get("jobs", [])

def update_files(new_structured_jobs):
    if not new_structured_jobs:
        print("No qualifying jobs found today.")
        return

    today = datetime.now().strftime("%Y-%m-%d")
    
    existing_jobs = load_json(JOBS_JSON_FILE, [])
    for job in new_structured_jobs:
        job["date_added"] = today
    updated_jobs = new_structured_jobs + existing_jobs
    save_json(JOBS_JSON_FILE, updated_jobs)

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
