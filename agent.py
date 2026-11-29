import os
import json
import requests
from datetime import datetime
from openai import OpenAI

# Initialize clients
client = OpenAI(api_key=os.environ["LLM_API_KEY"])
APIFY_TOKEN = os.environ["APIFY_API_TOKEN"]

# 1. Fetch Jobs via Apify LinkedIn Scraper
def fetch_linkedin_jobs():
    # Example using Apify's synchronous run endpoint for a LinkedIn Jobs actor
    url = f"https://apify.com{APIFY_TOKEN}"
    payload = {
        "urls": ["https://linkedin.com"],
        "count": 15
    }
    response = requests.post(url, json=payload)
    response.raise_for_status()
    return response.json()

# 2. Use AI Agent to Filter & Format
def process_jobs_with_ai(raw_jobs):
    prompt = f"""
    You are a career assistant. Review the following raw LinkedIn job listings.
    1. Filter out roles that are clearly unrelated to tech/engineering management or require skills outside of standard program/product management.
    2. Format the remaining jobs as a clean Markdown table with columns: | Role | Company | Location | Key Match Summary | Link |.
    3. Keep summaries under 15 words. Return ONLY the Markdown table rows (no headers).

    Raw Jobs:
    {json.dumps(raw_jobs[:10])} 
    """
    
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2
    )
    return response.choices[0].message.content.strip()

# 3. Save to GitHub Markdown File
def update_markdown(formatted_rows):
    today = datetime.now().strftime("%Y-%m-%d")
    file_path = "README.md"
    
    # Create header if file doesn't exist
    if not os.path.exists(file_path):
        with open(file_path, "w") as f:
            f.write("# Automated LinkedIn Job Board\n\n| Date | Role | Company | Location | Key Match Summary | Link |\n|---|---|---|---|---|---|\n")
            
    # Prepend date to each row and append to file
    lines = [f"| {today} {row}" for row in formatted_rows.split("\n") if row.startswith("|")]
    
    with open(file_path, "a") as f:
        f.write("\n".join(lines) + "\n")

if __name__ == "__main__":
    print("Fetching jobs...")
    jobs = fetch_linkedin_jobs()
    print(f"Found {len(jobs)} jobs. Processing with AI...")
    markdown_rows = process_jobs_with_ai(jobs)
    update_markdown(markdown_rows)
    print("Done!")