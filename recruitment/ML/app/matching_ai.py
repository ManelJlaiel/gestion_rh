
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

from app.schemas import CandidateProfile, JobRequirements, MatchInsights

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _get_groq_client() -> Groq:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is missing from recruitment/ML/.env")
    return Groq(api_key=api_key)


def analyze_job_match(
    candidate: CandidateProfile,
    job: JobRequirements
) -> MatchInsights:

    candidate_data = candidate.model_dump()
    job_data = job.model_dump()

    prompt = f"""
You are an expert recruitment assistant.

Analyze how well this candidate matches the job offer.

CANDIDATE PROFILE:
{json.dumps(candidate_data, ensure_ascii=False)}

JOB OFFER:
{json.dumps(job_data, ensure_ascii=False)}

Return a JSON object with exactly these fields:
- ai_explanation: explain the candidate's overall suitability.
- project_relevance: explain how relevant the candidate's projects are to this job.
- strengths: list the candidate's relevant strengths.
- recommendations: list skills or areas the candidate could improve.

Rules:
1. Use only information provided in the candidate profile.
2. Never invent experience, skills, projects or qualifications.
3. Pay special attention to projects, including their descriptions and technologies.
4. If professional experience is missing, evaluate relevant academic or personal projects fairly.
5. Do not change or calculate the match score.
6. Be objective and avoid assumptions based on personal characteristics.
7. Return valid JSON only.
"""

    # System prompt must explicitly instruct JSON output for Groq json_object mode
    messages = [
        {
            "role": "system",
            "content": "You are a fair and objective recruitment analysis assistant. You must respond strictly with valid JSON."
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
            temperature=0.2,
            max_tokens=700
        )
        result = response.choices[0].message.content
        return MatchInsights.model_validate_json(result)
    except Exception:
        # Fallback to openai/gpt-oss-120b
        response = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.2,
            max_tokens=700
        )
        result = response.choices[0].message.content
        return MatchInsights.model_validate_json(result)
