import json
from django import forms
from organization.models import Department
from .models import Candidate, JobOffer


class JobOfferForm(forms.ModelForm):
    skills_raw = forms.CharField(
        required=False,
        widget=forms.HiddenInput(attrs={"id": "id_skills_json"}),
    )

    class Meta:
        model = JobOffer
        fields = [
            "title",
            "department",
            "contract_type",
            "status",
            "description",
            "min_experience",
            "education_level",
            "certifications",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "ex. Backend Developer, Responsable RH, Designer UI/UX…",
                    "required": True,
                }
            ),
            "department": forms.Select(attrs={"class": "form-select"}),
            "contract_type": forms.Select(attrs={"class": "form-select"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Missions principales, responsabilités, environnement technique…",
                    "required": True,
                }
            ),
            "min_experience": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "ex. 2 ans, 3-5 ans, Débutant accepté…",
                }
            ),
            "education_level": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "ex. Bac+5 École d'ingénieurs, Master, Licence…",
                }
            ),
            "certifications": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 2,
                    "placeholder": "ex. AWS Certified Developer, Scrum Master, PMP (facultatif)…",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.all().order_by("name")
        self.fields["department"].empty_label = "Sélectionner un département (facultatif)"
        if self.instance and self.instance.pk and self.instance.skills:
            if isinstance(self.instance.skills, list):
                self.fields["skills_raw"].initial = json.dumps(self.instance.skills)

    def clean_skills_raw(self):
        raw = self.cleaned_data.get("skills_raw", "")
        if not raw:
            return []
        try:
            val = json.loads(raw)
            if isinstance(val, list):
                return [str(s).strip() for s in val if str(s).strip()]
        except Exception:
            return [s.strip() for s in raw.split(",") if s.strip()]
        return []

    def save(self, commit=True):
        instance = super().save(commit=False)
        skills = self.cleaned_data.get("skills_raw")
        if skills is not None:
            instance.skills = skills
        if commit:
            instance.save()
        return instance


class CandidateUploadForm(forms.ModelForm):
    class Meta:
        model = Candidate
        fields = ["cv_file"]
        widgets = {
            "cv_file": forms.FileInput(
                attrs={
                    "class": "form-control",
                    "accept": ".pdf,.doc,.docx",
                    "required": True,
                }
            ),
        }
