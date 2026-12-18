
from app.schemas import CandidateProfile, JobRequirements


def calculate_match_score(
    candidate: CandidateProfile,
    job: JobRequirements
):
    # Normalize candidate skills
    candidate_skills = {
        skill.strip().lower()
        for skill in candidate.skills
        if skill and str(skill).strip()
    }

    # Normalize required skills
    required_skills = {
        skill.strip().lower()
        for skill in job.skills
        if skill and str(skill).strip()
    }

    # 1. Skills score: 30 points (direct match + substring match e.g. 'react' in 'react.js')
    if required_skills:
        matched_skills = set()
        for req in required_skills:
            if req in candidate_skills or any(req in cs or cs in req for cs in candidate_skills):
                matched_skills.add(req)
        skills_score = (len(matched_skills) / len(required_skills)) * 30.0
    else:
        matched_skills = set()
        skills_score = 30.0

    # 2. Projects score: 30 points
    project_technologies = set()
    for project in (candidate.projects or []):
        for tech in (project.technologies or []):
            if tech and str(tech).strip():
                project_technologies.add(str(tech).strip().lower())
        desc = f"{project.name or ''} {project.description or ''}".lower()
        for req in required_skills:
            if req in desc:
                project_technologies.add(req)

    if required_skills:
        matched_project_technologies = project_technologies & required_skills
        if matched_project_technologies:
            projects_score = (len(matched_project_technologies) / len(required_skills)) * 30.0
        elif candidate.projects:
            # Candidate has solid real-world projects, reward project experience
            projects_score = min(30.0, len(candidate.projects) * 4.0)
        else:
            projects_score = 0.0
    else:
        projects_score = 30.0 if candidate.projects else 0.0

    # 3. Experience score: 15 points
    experience_score = 15.0 if candidate.experience else 0.0

    # 4. Education score: 15 points (intelligent keyword matching e.g. bac+5, ingénieur, master, licence)
    education_score = 0.0
    if not job.education_level:
        education_score = 15.0
    else:
        req_edu = job.education_level.lower()
        # Key terms to match
        edu_keywords = [
            w for w in req_edu.replace("+", " ").replace("-", " ").replace("/", " ").split()
            if len(w) >= 3 and w not in ["dans", "avec", "pour", "équivalent", "diplôme"]
        ]
        for education in (candidate.education or []):
            degree = (education.degree or "").lower()
            if req_edu in degree or any(kw in degree for kw in edu_keywords):
                education_score = 15.0
                break
        if education_score == 0 and candidate.education:
            # Has a degree even if title differs slightly
            education_score = 10.0

    # 5. Certifications score: 10 points
    candidate_certifications = [
        str(cert).strip().lower()
        for cert in (candidate.certifications or [])
        if cert and str(cert).strip()
    ]

    required_certifications = [
        str(cert).strip().lower()
        for cert in (job.certifications or [])
        if cert and str(cert).strip()
    ]

    if required_certifications:
        matched_certs = set()
        for r_cert in required_certifications:
            r_words = [w for w in r_cert.split() if len(w) > 2 and w not in ["un", "une", "atout", "plus", "souhaité"]]
            for c_cert in candidate_certifications:
                if r_cert in c_cert or (r_words and any(w in c_cert for w in r_words)):
                    matched_certs.add(r_cert)
                    break
        if matched_certs:
            certifications_score = (len(matched_certs) / len(required_certifications)) * 10.0
        elif candidate.certifications:
            certifications_score = 5.0
        else:
            certifications_score = 0.0
    else:
        certifications_score = 10.0 if candidate.certifications else 5.0

    # Final score (capped at 100)
    final_score = min(100.0, (
        skills_score
        + projects_score
        + experience_score
        + education_score
        + certifications_score
    ))

    return {
        "match_score": round(final_score, 2),

        "skills_score": round(skills_score, 2),
        "projects_score": round(projects_score, 2),
        "experience_score": round(experience_score, 2),
        "education_score": round(education_score, 2),
        "certifications_score": round(certifications_score, 2),

        "matched_skills": sorted(matched_skills),
        "missing_skills": sorted(required_skills - matched_skills)
    }

def get_recommendation(match_score: float) -> dict:
    if match_score >= 80:
        return {
            "recommendation": "Highly Recommended",
            "status": "shortlist_candidate",
            "reason": "Strong match with the job requirements."
        }

    elif match_score >= 60:
        return {
            "recommendation": "Recommended for Review",
            "status": "review_candidate",
            "reason": "Good match, but some requirements may need review."
        }

    else:
        return {
            "recommendation": "Low Match",
            "status": "not_recommended",
            "reason": "The candidate has limited alignment with the job requirements."
        }