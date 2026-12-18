import json
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from organization.models import Department
from .models import Candidate, JobOffer

User = get_user_model()


class RecruitmentTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username="admin_test", email="admin@example.com", password="password123"
        )
        self.rh_user = User.objects.create_user(
            username="rh_test", email="rh@example.com", password="password123", role="RH"
        )
        self.employee_user = User.objects.create_user(
            username="emp_test", email="emp@example.com", password="password123", role="EMPLOYE"
        )
        self.dept = Department.objects.create(name="Informatique")
        self.job = JobOffer.objects.create(
            title="Backend Developer",
            department=self.dept,
            contract_type="CDI",
            status="ACTIVE",
            description="Développement backend Python/Django.",
            skills=["Python", "Django", "PostgreSQL"],
            min_experience="2 ans",
            education_level="Bac+5",
            certifications="AWS Certified",
            created_by=self.admin_user,
        )

    def test_dashboard_accessible_by_admin(self):
        self.client.login(username="admin_test", password="password123")
        response = self.client.get(reverse("recruitment:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "CV Analyzer &amp; Recruitment")
        self.assertContains(response, "Backend Developer")
        self.assertContains(response, "Candidats")
        self.assertContains(response, "CVs Analysés")
        self.assertContains(response, "Présélectionnés")

    def test_dashboard_accessible_by_rh(self):
        self.client.login(username="rh_test", password="password123")
        response = self.client.get(reverse("recruitment:dashboard"))
        self.assertEqual(response.status_code, 200)

    def test_dashboard_denied_for_standard_employee(self):
        self.client.login(username="emp_test", password="password123")
        response = self.client.get(reverse("recruitment:dashboard"))
        self.assertEqual(response.status_code, 403)

    def test_job_create_with_sections(self):
        self.client.login(username="admin_test", password="password123")
        post_data = {
            "title": "Frontend Engineer",
            "department": self.dept.id,
            "contract_type": "CDI",
            "status": "ACTIVE",
            "description": "Développement UI React / TypeScript.",
            "skills_raw": json.dumps(["React", "TypeScript", "TailwindCSS"]),
            "min_experience": "3 ans",
            "education_level": "Bac+5",
            "certifications": "Scrum Master",
        }
        response = self.client.post(reverse("recruitment:job_create"), post_data)
        self.assertEqual(response.status_code, 302)
        created_job = JobOffer.objects.get(title="Frontend Engineer")
        self.assertEqual(created_job.skills, ["React", "TypeScript", "TailwindCSS"])
        self.assertEqual(created_job.min_experience, "3 ans")

    def test_job_detail_empty_candidates_initially(self):
        self.client.login(username="admin_test", password="password123")
        response = self.client.get(reverse("recruitment:job_detail", kwargs={"pk": self.job.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Backend Developer")
        self.assertContains(response, "Liste des candidats")
        self.assertContains(response, "Aucun candidat pour le moment")

    def test_candidate_upload_file_saved_locally(self):
        self.client.login(username="admin_test", password="password123")
        cv_content = b"%PDF-1.4 Mock CV Content"
        mock_file = SimpleUploadedFile("cv_ahmed.pdf", cv_content, content_type="application/pdf")

        post_data = {
            "cv_file": mock_file,
        }
        response = self.client.post(
            reverse("recruitment:candidate_upload", kwargs={"pk": self.job.pk}), post_data
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.job.candidates.count(), 1)
        candidate = self.job.candidates.first()
        self.assertEqual(candidate.full_name, "Ahmed")
        self.assertTrue(candidate.cv_file.name.startswith("cvs/"))

    def test_candidate_approve_creates_employee(self):
        self.client.login(username="admin_test", password="password123")
        candidate = Candidate.objects.create(
            job_offer=self.job,
            full_name="Eya Kouki",
            email="koukieya43@gmail.com",
            phone="+216 20 443 493",
            ai_match_score=85.0,
            status="PENDING",
            candidate_profile={"personal_info": {"location": "Ben Arous, Tunisie"}},
        )

        response = self.client.post(reverse("recruitment:candidate_approve", kwargs={"pk": candidate.pk}))
        self.assertEqual(response.status_code, 302)

        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "SHORTLISTED")
        self.assertIsNotNone(candidate.employee)
        emp = candidate.employee
        self.assertEqual(emp.first_name, "Eya")
        self.assertEqual(emp.last_name, "Kouki")
        self.assertEqual(emp.email, "koukieya43@gmail.com")
        self.assertEqual(emp.department, self.dept)
        self.assertEqual(emp.job_title, "Backend Developer")
        self.assertEqual(emp.contract_type, "CDI")
        self.assertEqual(float(emp.base_salary), 1500.0)
        self.assertTrue(emp.matricule.startswith("EMP-"))

    def test_candidate_reject_updates_status(self):
        self.client.login(username="admin_test", password="password123")
        candidate = Candidate.objects.create(
            job_offer=self.job,
            full_name="Jean Dupont",
            email="jean.dupont@example.com",
            ai_match_score=20.0,
            status="PENDING",
        )

        response = self.client.post(reverse("recruitment:candidate_reject", kwargs={"pk": candidate.pk}))
        self.assertEqual(response.status_code, 302)

        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "REJECTED")
        self.assertIsNone(candidate.employee)

    def test_candidate_profile_view(self):
        self.client.login(username="admin_test", password="password123")
        candidate = Candidate.objects.create(
            job_offer=self.job,
            full_name="Eya Kouki",
            email="koukieya43@gmail.com",
            phone="+216 20 443 493",
            ai_match_score=74.0,
            status="PENDING",
            candidate_profile={
                "professional_title": "Développeuse Full-Stack",
                "summary": "Passionnée par le développement",
                "skills": ["Python", "Django"],
            },
            matching_result={
                "match_score": 74.0,
                "skills_score": 80.0,
                "ai_analysis": {
                    "strengths": ["Strong motivation"],
                    "recommendations": ["Improve tests"],
                },
            },
        )
        response = self.client.get(reverse("recruitment:candidate_profile", kwargs={"pk": candidate.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Eya Kouki")
        self.assertContains(response, "Développeuse Full-Stack")
        self.assertContains(response, "Approuver")
        self.assertContains(response, "Refuser")

    def test_candidate_recommendation_properties_and_display(self):
        self.client.login(username="admin_test", password="password123")
        rec_candidate = Candidate.objects.create(
            job_offer=self.job,
            full_name="Alice Recommended",
            email="alice@example.com",
            ai_match_score=85,
            status="PENDING",
            matching_result={
                "match_score": 85,
                "recommendation": {
                    "recommendation": "Highly Recommended",
                    "status": "shortlist_candidate",
                    "reason": "Strong match with the job requirements.",
                },
            },
        )
        non_rec_candidate = Candidate.objects.create(
            job_offer=self.job,
            full_name="Bob LowMatch",
            email="bob@example.com",
            ai_match_score=40,
            status="PENDING",
            matching_result={
                "match_score": 40,
                "recommendation": {
                    "recommendation": "Low Match",
                    "status": "not_recommended",
                    "reason": "Limited alignment.",
                },
            },
        )

        self.assertTrue(rec_candidate.is_recommended)
        self.assertFalse(non_rec_candidate.is_recommended)
        self.assertEqual(rec_candidate.recommendation_label, "Recommandé")

        # Vérification dans la liste des candidats (job_detail)
        response = self.client.get(reverse("recruitment:job_detail", kwargs={"pk": self.job.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice Recommended")
        self.assertContains(response, "Bob LowMatch")
        # Le badge Recommandé est bien présent pour Alice
        self.assertContains(response, "Recommandé")

    def test_candidate_delete(self):
        candidate = Candidate.objects.create(
            job_offer=self.job,
            full_name="Karim ToDelete",
            email="karim@example.com",
            status="PENDING",
        )
        delete_url = reverse("recruitment:candidate_delete", kwargs={"pk": candidate.pk})

        self.client.login(username="emp_test", password="password123")
        self.assertEqual(self.client.post(delete_url).status_code, 403)
        self.assertTrue(Candidate.objects.filter(pk=candidate.pk).exists())

        self.client.login(username="rh_test", password="password123")
        self.assertEqual(self.client.get(delete_url).status_code, 405)
        response = self.client.post(delete_url)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Candidate.objects.filter(pk=candidate.pk).exists())

    def test_candidate_approve_creates_user_account_and_password_reset(self):
        self.client.login(username="rh_test", password="password123")
        candidate = Candidate.objects.create(
            job_offer=self.job,
            full_name="Sonia Mansour",
            email="sonia@example.com",
            status="PENDING",
        )
        self.client.post(reverse("recruitment:candidate_approve", kwargs={"pk": candidate.pk}))
        candidate.refresh_from_db()
        emp = candidate.employee
        self.assertIsNotNone(emp.user)
        self.assertEqual(emp.user.username, emp.matricule)
        self.assertFalse(emp.user.has_usable_password())

        reset_resp = self.client.post(
            reverse("organization:employee_reset_password", args=[emp.pk]),
            {"custom_password": "SoniaAccess2026!"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.client.logout()

        login_resp = self.client.post(
            reverse("login"),
            {"username": emp.matricule, "password": "SoniaAccess2026!"},
        )
        self.assertEqual(login_resp.status_code, 302)
        self.assertEqual(str(self.client.session.get("_auth_user_id")), str(emp.user.pk))

