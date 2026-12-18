from fastapi import FastAPI, UploadFile, File, HTTPException
from pathlib import Path
from app.ai_service import analyze_cv
from fastapi import Form
from app.matching_service import calculate_match_score, get_recommendation
import json
from app.extractor import extract_text
from app.schemas import (
    CandidateProfile,
    JobRequirements,
    MatchingRequest
)
from app.matching_service import calculate_match_score
from app.matching_ai import analyze_job_match


app = FastAPI(
    title="Rhizo CV Analyzer",
    description="AI-powered CV analysis service for Rhizo",
    version="1.0.0"
)

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

ALLOWED_EXTENSIONS = {".pdf", ".docx"}


@app.get("/")
def home():
    return {"message": "Rhizo CV Analyzer API is running!"}


@app.get("/health")
def health_check():
    return {"status": "healthy"}


@app.post("/upload-cv")
async def upload_cv(file: UploadFile = File(...)):

    file_extension = Path(file.filename).suffix.lower()

    if file_extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Only PDF and DOCX files are supported."
        )

    file_content = await file.read()

    if not file_content:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty."
        )

    file_path = UPLOAD_DIR / file.filename
    file_path.write_bytes(file_content)

    try:
        extracted_text = extract_text(file_content, file_extension)

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Text extraction failed: {str(e)}"
        )

    if not extracted_text:
        raise HTTPException(
            status_code=422,
            detail="No text could be extracted from this CV."
        )

    return {
        "message": "CV uploaded and text extracted successfully!",
        "filename": file.filename,
        "file_size": len(file_content),
        "status": "extracted",
        "extracted_text": extracted_text
    }

@app.post("/analyze-cv")
async def analyze_uploaded_cv(file: UploadFile = File(...)):

    file_extension = Path(file.filename).suffix.lower()

    if file_extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Only PDF and DOCX files are supported."
        )

    file_content = await file.read()

    if not file_content:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty."
        )

    try:
        extracted_text = extract_text(file_content, file_extension)

        if not extracted_text:
            raise HTTPException(
                status_code=422,
                detail="No text could be extracted from this CV."
            )

        candidate_profile = analyze_cv(extracted_text)

        return {
            "message": "CV analyzed successfully!",
            "filename": file.filename,
            "status": "analyzed",
            "candidate_profile": candidate_profile.model_dump()
        }

    except HTTPException:
        raise

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"CV analysis failed: {str(e)}"
        )

@app.post("/match-cv")
async def match_cv(request: MatchingRequest):
    try:
        candidate = request.candidate
        job = request.job

        # Step 1: Python scoring
        score_result = calculate_match_score(candidate, job)

        # Step 2: Groq AI analysis
        ai_result = analyze_job_match(candidate, job)

        # Step 3: Combine results
        return {
            "message": "Candidate matching completed successfully!",
            "status": "matched",
            "matching_result": {
                **score_result,
                "ai_analysis": ai_result.model_dump()
            }
        }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Candidate matching failed: {str(e)}"
        )


@app.post("/analyze-and-match")
async def analyze_and_match(
    file: UploadFile = File(...),
    job: str = Form(...)
):
    try:
        extension = Path(file.filename).suffix.lower()

        if extension not in ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Only PDF and DOCX files are supported.")

        content = await file.read()
        extracted_text = extract_text(content, extension)

        if not extracted_text:
            raise HTTPException(status_code=422, detail="No text extracted from CV.")

        job_data = JobRequirements.model_validate(json.loads(job))

        candidate = analyze_cv(extracted_text)
        score_result = calculate_match_score(candidate, job_data)
        recommendation_result = get_recommendation(score_result["match_score"])

        try:
            ai_result = analyze_job_match(candidate, job_data)
            ai_dict = ai_result.model_dump()
        except Exception:
            ai_dict = {
                "ai_explanation": f"Candidat analysé avec un score global de {score_result.get('match_score', 0)}%.",
                "project_relevance": "Analyse effectuée sur la base des compétences et technologies de l'offre.",
                "strengths": score_result.get("matched_skills", []),
                "recommendations": score_result.get("missing_skills", []),
            }

        return {
            "message": "CV analyzed and matched successfully!",
            "candidate_profile": candidate.model_dump(),
            "matching_result": {
                **score_result,
                "recommendation": recommendation_result,
                "ai_analysis": ai_dict,
            }
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))