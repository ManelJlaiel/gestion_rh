
from app.schemas import CandidateProfile, PersonalInfo, Project, JobRequirements
from app.matching_service import calculate_match_score

# Sample candidate
candidate = CandidateProfile(
    personal_info=PersonalInfo(
        full_name="Ahmed Kouki"
    ),
    skills=["Python", "HTML", "CSS", "JavaScript"],
    projects=[
        Project(
            name="Student Management System",
            description="A student management application",
            technologies=["Python", "HTML", "CSS"]
        )
    ]
)

# Sample job offer
job = JobRequirements(
    title="Python Developer",
    description="Looking for a junior Python developer",
    skills=["Python", "Django", "HTML", "CSS"],
    min_experience="1 year",
    education_level=None,
    certifications=[]
)

result = calculate_match_score(candidate, job)

print("MATCHING RESULT:")
print(result)

from app.matching_service import get_recommendation

result = get_recommendation(85)

print("RECOMMENDATION:", result)