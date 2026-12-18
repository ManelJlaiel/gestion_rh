import json
import logging

import httpx
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from organization.models import Department

from .forms import CandidateUploadForm, JobOfferForm
from .models import Candidate, JobOffer

logger = logging.getLogger(__name__)

# URL du service ML FastAPI (port 8001 dédié au microservice ML ; Django tourne sur 8000)
ML_API_URL = getattr(settings, "ML_API_URL", "http://127.0.0.1:8001")


def check_recruitment_access(user):
    """Admin et RH ont plein accès, les managers ont un accès consultation/gestion."""
    return user.is_authenticated and (user.is_admin_role or user.role in ["RH", "MANAGER"])


@login_required
def dashboard(request):
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    # Statistiques globales
    total_candidates = Candidate.objects.count()
    analyzed_cvs = Candidate.objects.filter(ai_match_score__isnull=False).count()
    shortlisted_candidates = Candidate.objects.filter(status=Candidate.Status.SHORTLISTED).count()

    # Filtres
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip().upper()

    job_offers_qs = JobOffer.objects.select_related("department").prefetch_related("candidates")

    if q:
        job_offers_qs = job_offers_qs.filter(
            Q(title__icontains=q)
            | Q(department__name__icontains=q)
            | Q(contract_type__icontains=q)
            | Q(description__icontains=q)
        )

    # Comptes par statut pour les onglets
    all_jobs = list(job_offers_qs)
    total_offers_count = len(all_jobs)
    active_count = sum(1 for j in all_jobs if j.status == JobOffer.Status.ACTIVE)
    paused_count = sum(1 for j in all_jobs if j.status == JobOffer.Status.PAUSED)
    closed_count = sum(1 for j in all_jobs if j.status == JobOffer.Status.CLOSED)

    if status_filter in [JobOffer.Status.ACTIVE, JobOffer.Status.PAUSED, JobOffer.Status.CLOSED]:
        filtered_jobs = [j for j in all_jobs if j.status == status_filter]
    else:
        filtered_jobs = all_jobs

    form = JobOfferForm()

    context = {
        "total_candidates": total_candidates,
        "analyzed_cvs": analyzed_cvs,
        "shortlisted_candidates": shortlisted_candidates,
        "job_offers": filtered_jobs,
        "total_offers_count": total_offers_count,
        "active_count": active_count,
        "paused_count": paused_count,
        "closed_count": closed_count,
        "selected_status": status_filter,
        "q": q,
        "form": form,
        "departments": Department.objects.all().order_by("name"),
    }
    return render(request, "recruitment/dashboard.html", context)


@login_required
def job_create(request):
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    if request.method == "POST":
        form = JobOfferForm(request.POST)
        if form.is_valid():
            job = form.save(commit=False)
            job.created_by = request.user
            job.save()
            messages.success(request, f"L'offre d'emploi « {job.title} » a été créée avec succès.")
            return redirect("recruitment:job_detail", pk=job.pk)
        else:
            messages.error(request, "Erreur lors de la création de l'offre. Veuillez vérifier les champs.")
            return redirect("recruitment:dashboard")

    return redirect("recruitment:dashboard")


@login_required
def job_edit(request, pk):
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    job = get_object_or_404(JobOffer, pk=pk)

    if request.method == "POST":
        form = JobOfferForm(request.POST, instance=job)
        if form.is_valid():
            job = form.save()
            messages.success(request, f"L'offre d'emploi « {job.title} » a été modifiée avec succès.")
            return redirect("recruitment:job_detail", pk=job.pk)
        else:
            messages.error(request, "Erreur lors de la modification de l'offre. Veuillez vérifier les champs.")
    else:
        form = JobOfferForm(instance=job)

    context = {
        "job": job,
        "form": form,
        "departments": Department.objects.all().order_by("name"),
    }
    return render(request, "recruitment/job_form.html", context)


@login_required
@require_POST
def job_delete(request, pk):
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    job = get_object_or_404(JobOffer, pk=pk)
    title = job.title

    # Supprimer uniquement les candidats NON approuvés (sans fiche employé liée)
    non_approved_qs = job.candidates.filter(employee__isnull=True)
    deleted_count = non_approved_qs.count()
    non_approved_qs.delete()

    # Les candidats approuvés (employee non null) gardent leur fiche ;
    # leur job_offer deviendra NULL grâce au SET_NULL (déclenché par job.delete()).
    job.delete()

    msg = f"L'offre « {title} » a été supprimée."
    if deleted_count:
        msg += f" {deleted_count} candidature(s) non approuvée(s) ont également été supprimées."
    messages.success(request, msg)
    return redirect("recruitment:dashboard")


@login_required
def job_detail(request, pk):
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    job = get_object_or_404(JobOffer.objects.select_related("department"), pk=pk)

    # Filtre sur les candidats
    q = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip().upper()

    candidates_qs = job.candidates.all()
    if q:
        candidates_qs = candidates_qs.filter(
            Q(full_name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q)
        )

    all_candidates = list(candidates_qs)
    total_candidates_count = len(all_candidates)
    pending_count = sum(1 for c in all_candidates if c.status == Candidate.Status.PENDING)
    shortlisted_count = sum(1 for c in all_candidates if c.status == Candidate.Status.SHORTLISTED)
    rejected_count = sum(1 for c in all_candidates if c.status == Candidate.Status.REJECTED)
    analyzed_count = sum(1 for c in all_candidates if c.ai_match_score is not None)
    # Candidats approuvés = ceux qui ont une fiche employé liée
    approved_count = sum(1 for c in all_candidates if c.employee_id is not None)
    non_approved_count = total_candidates_count - approved_count

    if status_filter in [Candidate.Status.PENDING, Candidate.Status.SHORTLISTED, Candidate.Status.REJECTED]:
        filtered_candidates = [c for c in all_candidates if c.status == status_filter]
    else:
        filtered_candidates = all_candidates

    upload_form = CandidateUploadForm()

    context = {
        "job": job,
        "candidates": filtered_candidates,
        "total_candidates_count": total_candidates_count,
        "analyzed_count": analyzed_count,
        "shortlisted_count": shortlisted_count,
        "pending_count": pending_count,
        "rejected_count": rejected_count,
        "approved_count": approved_count,
        "non_approved_count": non_approved_count,
        "selected_status": status_filter,
        "q": q,
        "upload_form": upload_form,
    }
    return render(request, "recruitment/job_detail.html", context)


@login_required
def candidate_upload(request, pk):
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    job = get_object_or_404(JobOffer, pk=pk)

    if request.method == "POST":
        form = CandidateUploadForm(request.POST, request.FILES)
        if form.is_valid():
            candidate = form.save(commit=False)
            candidate.job_offer = job

            # Extract readable name from filename as fallback
            if not candidate.full_name and candidate.cv_file:
                import os
                raw_name = os.path.splitext(candidate.cv_file.name)[0]
                clean = raw_name.replace("_", " ").replace("-", " ").strip()
                for prefix in ["cv", "resume", "curriculum"]:
                    if clean.lower().startswith(prefix):
                        clean = clean[len(prefix):].strip()
                candidate.full_name = clean.title() if clean else "Candidat"

            candidate.save()

            # ── Call ML FastAPI: analyze-and-match ──────────────────────────
            try:
                # Extraire strictement les 6 champs de JobOffer pour JobRequirements
                skills_list = []
                if isinstance(job.skills, list):
                    skills_list = [str(s).strip() for s in job.skills if str(s).strip()]
                elif isinstance(job.skills, str) and job.skills.strip():
                    try:
                        parsed = json.loads(job.skills)
                        if isinstance(parsed, list):
                            skills_list = [str(s).strip() for s in parsed if str(s).strip()]
                        else:
                            skills_list = [s.strip() for s in job.skills.split(",") if s.strip()]
                    except Exception:
                        skills_list = [s.strip() for s in job.skills.split(",") if s.strip()]

                certs_list = []
                if isinstance(job.certifications, list):
                    certs_list = [str(c).strip() for c in job.certifications if str(c).strip()]
                elif job.certifications:
                    certs_list = [c.strip() for c in job.certifications.replace("\n", ",").split(",") if c.strip()]

                job_requirements = {
                    "title": job.title,
                    "description": job.description or None,
                    "skills": skills_list,
                    "min_experience": job.min_experience or None,
                    "education_level": job.education_level or None,
                    "certifications": certs_list,
                }

                # Lire les octets du fichier CV (garantir seek(0) et nom propre)
                import mimetypes
                import os

                candidate.cv_file.open("rb")
                candidate.cv_file.seek(0)
                cv_bytes = candidate.cv_file.read()
                candidate.cv_file.close()

                filename = os.path.basename(candidate.cv_file.name.replace("\\", "/"))
                mime_type = mimetypes.guess_type(filename)[0] or "application/pdf"

                # Tenter l'URL configurée (http://127.0.0.1:8001 par défaut) sans boucler sur l'hôte Django actuel
                current_host = request.get_host()
                candidate_urls = [ML_API_URL]
                if "8001" in ML_API_URL and ":8000" not in current_host:
                    candidate_urls.append("http://127.0.0.1:8000")
                elif "8000" in ML_API_URL and ":8001" not in current_host:
                    candidate_urls.append("http://127.0.0.1:8001")

                response = None
                last_error = None
                for base_url in candidate_urls:
                    try:
                        with httpx.Client(timeout=httpx.Timeout(120.0, connect=2.0)) as client:
                            response = client.post(
                                f"{base_url}/analyze-and-match",
                                files={"file": (filename, cv_bytes, mime_type)},
                                data={"job": json.dumps(job_requirements)},
                            )
                        break
                    except httpx.ConnectError as ce:
                        last_error = ce
                        continue

                if response is None:
                    raise last_error or httpx.ConnectError("Impossible de contacter le serveur ML")

                if response.status_code == 200:
                    ml_data = response.json()
                    profile = ml_data.get("candidate_profile", {})
                    matching = ml_data.get("matching_result", {})

                    # Update candidate with ML results
                    candidate.candidate_profile = profile
                    candidate.matching_result = matching
                    candidate.ai_match_score = int(round(matching.get("match_score", 0)))

                    # Build analysis summary from AI insights
                    ai_analysis = matching.get("ai_analysis", {})
                    summary_parts = []
                    if ai_analysis.get("ai_explanation"):
                        summary_parts.append(ai_analysis["ai_explanation"])
                    if ai_analysis.get("strengths"):
                        summary_parts.append("Forces : " + ", ".join(ai_analysis["strengths"]))
                    candidate.analysis_summary = "\n\n".join(summary_parts)

                    # Update personal_info (full_name, email, phone)
                    pi = profile.get("personal_info", {})
                    if pi.get("full_name"):
                        candidate.full_name = pi["full_name"]
                    if pi.get("email"):
                        candidate.email = pi["email"]
                    if pi.get("phone"):
                        candidate.phone = pi["phone"]

                    candidate.save()
                    messages.success(
                        request,
                        f"CV analysé avec succès ! Score de matching : {candidate.ai_match_score}%",
                    )
                else:
                    try:
                        err_detail = response.json().get("detail", response.text)
                    except Exception:
                        err_detail = response.text
                    logger.warning("ML API returned %s: %s", response.status_code, err_detail)
                    messages.warning(
                        request,
                        f"CV téléversé, mais le serveur ML a renvoyé une erreur ({response.status_code}) : {str(err_detail)[:150]}",
                    )

            except httpx.ConnectError:
                logger.warning("ML API not reachable at %s", ML_API_URL)
                messages.warning(
                    request,
                    f"CV téléversé localement. L'analyse IA est indisponible (démarrez le serveur ML sur {ML_API_URL}).",
                )
            except Exception as exc:
                logger.exception("ML analysis error: %s", exc)
                messages.warning(request, f"CV téléversé. Erreur d'analyse IA : {exc}")
            # ────────────────────────────────────────────────────────────────

        else:
            messages.error(request, "Veuillez sélectionner un fichier CV valide (.pdf, .doc, .docx).")

    return redirect("recruitment:job_detail", pk=job.pk)


@login_required
def candidate_profile_view(request, pk):
    """Page détaillée d'un candidat avec son profil IA et son score de matching."""
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    candidate = get_object_or_404(
        Candidate.objects.select_related("job_offer", "job_offer__department", "employee"),
        pk=pk,
    )
    return render(request, "recruitment/candidate_profile.html", {"candidate": candidate})


@login_required
def candidate_approve(request, pk):
    """Approuve le candidat et l'ajoute automatiquement dans la table des Employés."""
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    candidate = get_object_or_404(
        Candidate.objects.select_related("job_offer", "job_offer__department", "employee"),
        pk=pk,
    )

    candidate.status = Candidate.Status.SHORTLISTED

    # Créer ou lier l'employé si pas encore créé
    if not candidate.employee:
        from decimal import Decimal
        from django.utils import timezone
        from organization.models import ContractType, Employee

        parts = (candidate.full_name or "Candidat").strip().split(" ", 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else parts[0]

        job_ct = candidate.job_offer.contract_type
        ct_map = {
            "CDI": ContractType.CDI,
            "CDD": ContractType.CDD,
            "STAGE": ContractType.STAGE,
            "Stage": ContractType.STAGE,
            "SIVP": ContractType.SIVP,
        }
        contract_type = ct_map.get(job_ct, ContractType.CDI)

        location = ""
        if candidate.candidate_profile:
            location = candidate.candidate_profile.get("personal_info", {}).get("location") or ""

        employee = Employee.objects.create(
            first_name=first_name,
            last_name=last_name,
            email=candidate.email or "",
            phone=candidate.phone or "",
            address=location,
            job_title=candidate.job_offer.title,
            department=candidate.job_offer.department,
            hire_date=timezone.localdate(),
            contract_type=contract_type,
            base_salary=Decimal("1500.000"),
            is_active=True,
        )

        # Créer le compte d'accès associé (identifiant = matricule) avec mot de passe à réinitialiser
        from django.contrib.auth import get_user_model
        User = get_user_model()
        base_username = employee.matricule
        username = base_username
        suffix = 1
        while User.objects.filter(username__iexact=username).exists():
            username = f"{base_username}-{suffix}"
            suffix += 1
        user_account = User(
            username=username,
            first_name=first_name,
            last_name=last_name,
            email=candidate.email or "",
            role=User.Role.EMPLOYE,
            is_active=True,
        )
        user_account.set_unusable_password()
        user_account.save()
        employee.user = user_account
        employee.save(update_fields=["user"])

        candidate.employee = employee

        # Enregistrer automatiquement le CV du candidat dans ses documents
        if candidate.cv_file:
            from organization.models import Document
            Document.objects.get_or_create(
                employee=employee,
                doc_type=Document.DocType.CV,
                defaults={
                    "title": f"CV - {candidate.full_name}",
                    "file": candidate.cv_file,
                    "uploaded_by": request.user,
                },
            )

        messages.success(
            request,
            f"🎉 Le candidat « {candidate.full_name} » a été approuvé et ajouté avec succès à la liste des Employés (Matricule : {employee.matricule}) !",
        )
    else:
        messages.success(request, f"Le statut du candidat « {candidate.full_name} » est maintenant approuvé.")

    candidate.save()

    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url:
        return redirect(next_url)
    return redirect("recruitment:job_detail", pk=candidate.job_offer.pk)


@login_required
def candidate_reject(request, pk):
    """Marque le candidat comme refusé."""
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    candidate = get_object_or_404(Candidate, pk=pk)
    candidate.status = Candidate.Status.REJECTED
    candidate.save()

    messages.info(request, f"Le candidat « {candidate.full_name} » a été marqué comme refusé.")

    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url:
        return redirect(next_url)
    return redirect("recruitment:job_detail", pk=candidate.job_offer.pk)


@login_required
@require_POST
def candidate_delete(request, pk):
    """Supprime une candidature de la liste (sans supprimer une éventuelle fiche employé liée)."""
    if not check_recruitment_access(request.user):
        raise PermissionDenied("Accès réservé aux administrateurs et au service RH.")

    candidate = get_object_or_404(Candidate, pk=pk)
    job_pk = candidate.job_offer_id
    name = candidate.full_name or "Candidat"

    # Conserver le fichier si un employé approuvé l'utilise dans son dossier
    if candidate.cv_file and not candidate.employee_id:
        candidate.cv_file.delete(save=False)

    candidate.delete()
    messages.success(request, f"Le candidat « {name} » a été supprimé.")

    next_url = request.POST.get("next")
    if next_url:
        return redirect(next_url)
    if job_pk:
        return redirect("recruitment:job_detail", pk=job_pk)
    return redirect("recruitment:dashboard")
