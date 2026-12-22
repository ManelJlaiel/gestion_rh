
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

from app.schemas import CandidateProfile

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _get_groq_client() -> Groq:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is missing from recruitment/ML/.env")
    return Groq(api_key=api_key)

def analyze_cv(extracted_text: str) -> CandidateProfile:
    prompt = f"""
Extract all candidate information thoroughly from this CV into a complete JSON object.
You must extract ALL sections and items:
- personal_info: full_name, email, phone, location
- professional_title
- summary
- education: list of objects with (degree, institution, graduation_year)
- experience: list of objects with (company, job_title, duration, responsibilities)
- skills: list of all technical and soft skill strings mentioned (programming languages, frameworks, cloud, tools, UI/UX, etc.)
- certifications: list of all certification and certificate strings (e.g. DataCamp, Scrum, etc.)
- languages: list of objects with (name, level)
- projects: list of objects with (name, description, technologies, role, duration)

Rules:
1. Be thorough: extract ALL projects and ALL certifications explicitly present in the CV text.
2. Never invent or guess information.
3. Use null for missing individual values and empty lists [] for missing collections.
4. Return valid JSON only.

CV TEXT:
{extracted_text}
"""

    messages = [
        {
            "role": "system",
            "content": "You are a comprehensive and precise CV parsing assistant. You must extract all sections (including all projects, certifications, and skills) and respond strictly with valid JSON."
        },
        {
            "role": "user",
            "content": prompt
        }
    ]

    client = _get_groq_client()
    try:
        response = client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=4000
        )
        result = response.choices[0].message.content
        data = json.loads(result)
    except Exception:
        response = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=4000
        )
        result = response.choices[0].message.content
        data = json.loads(result)

    # Ensure collection fields are always lists
    list_fields = [
        "education",
        "experience",
        "skills",
        "certifications",
        "languages",
        "projects"
    ]

    for field in list_fields:
        value = data.get(field)

        if value is None:
            data[field] = []
        elif isinstance(value, dict):
            data[field] = [value]
        elif not isinstance(value, list):
            data[field] = []

    return CandidateProfile.model_validate(data)
