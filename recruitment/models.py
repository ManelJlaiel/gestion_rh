from django.conf import settings
from django.db import models


class JobOffer(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        PAUSED = "PAUSED", "En pause"
        CLOSED = "CLOSED", "Clôturée"

    class ContractTypeChoice(models.TextChoices):
        CDI = "CDI", "CDI"
        CDD = "CDD", "CDD"
        STAGE = "Stage", "Stage"
        FREELANCE = "Freelance", "Freelance"
        ALTERNANCE = "Alternance", "Alternance"
        SIVP = "SIVP", "SIVP"

    title = models.CharField("titre du poste", max_length=200)
    department = models.ForeignKey(
        "organization.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="job_offers",
        verbose_name="département",
    )
    contract_type = models.CharField(
        "type de contrat",
        max_length=20,
        choices=ContractTypeChoice.choices,
        default=ContractTypeChoice.CDI,
    )
    status = models.CharField(
        "statut",
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    description = models.TextField("description détaillée du poste")
    skills = models.JSONField("compétences requises", default=list, blank=True)
    min_experience = models.CharField("expérience minimale", max_length=100, default="2 ans")
    education_level = models.CharField("niveau d'études", max_length=150, default="Bac+5 ou équivalent")
    certifications = models.TextField("certifications / qualifications additionnelles", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_jobs",
    )

    class Meta:
        verbose_name = "offre d'emploi"
        verbose_name_plural = "offres d'emploi"
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def candidates_count(self):
        return self.candidates.count()

    @property
    def shortlisted_count(self):
        return self.candidates.filter(status=Candidate.Status.SHORTLISTED).count()

    @property
    def analyzed_count(self):
        return self.candidates.filter(ai_match_score__isnull=False).count()


class Candidate(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "En attente"
        SHORTLISTED = "SHORTLISTED", "Présélectionné"
        REJECTED = "REJECTED", "Refusé"

    job_offer = models.ForeignKey(
        JobOffer,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="candidates",
        verbose_name="offre d'emploi",
    )
    full_name = models.CharField("nom complet", max_length=150, blank=True, default="")
    email = models.EmailField("e-mail", blank=True)
    phone = models.CharField("téléphone", max_length=30, blank=True)
    cv_file = models.FileField("fichier CV", upload_to="cvs/%Y/%m/")
    status = models.CharField(
        "statut",
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    ai_match_score = models.IntegerField("score IA (%)", null=True, blank=True)
    analysis_summary = models.TextField("résumé de l'analyse", blank=True)

    # ML enriched profile (stored after /analyze-and-match call)
    candidate_profile = models.JSONField("profil extrait par IA", null=True, blank=True)
    matching_result   = models.JSONField("résultat matching IA",  null=True, blank=True)

    # Lien vers l'employé créé après approbation
    employee = models.ForeignKey(
        "organization.Employee",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recruitment_candidates",
        verbose_name="fiche employé créée",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "candidat"
        verbose_name_plural = "candidats"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.full_name} - {self.job_offer.title}"

    @property
    def display_email(self):
        if self.email:
            return self.email
        if self.candidate_profile and isinstance(self.candidate_profile, dict):
            return self.candidate_profile.get("personal_info", {}).get("email") or ""
        return ""

    @property
    def display_phone(self):
        if self.phone:
            return self.phone
        if self.candidate_profile and isinstance(self.candidate_profile, dict):
            return self.candidate_profile.get("personal_info", {}).get("phone") or ""
        return ""

    @property
    def recommendation_data(self):
        """Retourne le bloc recommandation issu de matching_result si présent."""
        if not self.matching_result or not isinstance(self.matching_result, dict):
            return None
        rec = self.matching_result.get("recommendation")
        if isinstance(rec, dict):
            return rec
        if isinstance(rec, str):
            status = "not_recommended" if ("not" in rec.lower() or "low" in rec.lower() or "refus" in rec.lower()) else "recommended"
            return {"recommendation": rec, "status": status}
        return None

    @property
    def is_recommended(self):
        """
        Détermine si le candidat est recommandé par l'IA.
        Se base sur matching_result['recommendation'] en priorité, ou sur le score IA >= 60%.
        """
        rec_data = self.recommendation_data
        if rec_data:
            status = str(rec_data.get("status", "")).lower()
            rec_text = str(rec_data.get("recommendation", "")).lower()
            if status == "not_recommended" or "low match" in rec_text or "non" in rec_text:
                return False
            if status in ["shortlist_candidate", "review_candidate", "recommended"] or "recommend" in rec_text or "recommand" in rec_text:
                return True
            return False

        # Fallback pour les candidats existants ou sans clé explicite (>= 60%)
        if self.ai_match_score is not None:
            return self.ai_match_score >= 60
        return False

    @property
    def recommendation_label(self):
        """Libellé affiché sur le badge."""
        rec_data = self.recommendation_data
        if rec_data:
            status = str(rec_data.get("status", "")).lower()
            rec_text = str(rec_data.get("recommendation", "")).lower()
            if status == "shortlist_candidate" or "highly" in rec_text or "hautement" in rec_text:
                return "Recommandé"
            elif status == "review_candidate" or "recommend" in rec_text or "recommand" in rec_text:
                return "Recommandé"
        return "Recommandé"

    @property
    def recommendation_reason(self):
        """Raison ou explication de la recommandation."""
        rec_data = self.recommendation_data
        if rec_data and rec_data.get("reason"):
            return rec_data.get("reason")
        if self.ai_match_score is not None:
            return f"Score de matching IA : {self.ai_match_score}%"
        return ""
