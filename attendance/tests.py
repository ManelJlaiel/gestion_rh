from datetime import date, time
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance
from organization.models import Department, Employee


class AttendanceFeatureTests(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Informatique")
        self.admin_user = User.objects.create_user(
            username="admin_test", password="Password123!", role="ADMIN", is_staff=True, is_superuser=True
        )
        self.rh_user = User.objects.create_user(
            username="rh_test", password="Password123!", role="RH"
        )
        self.emp_user = User.objects.create_user(
            username="emp_test", password="Password123!", role="EMPLOYE"
        )
        self.employee = Employee.objects.create(
            user=self.emp_user,
            matricule="EMP-TEST",
            first_name="Amine",
            last_name="Test",
            department=self.dept,
            hire_date=date(2024, 1, 1),
            base_salary=2000.00,
            is_active=True,
        )

    def test_employee_can_check_in(self):
        self.client.force_login(self.emp_user)
        response = self.client.post(
            reverse("attendance:mark"),
            {"next": reverse("home")},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        att = Attendance.objects.get(employee=self.employee, date=timezone.localdate())
        self.assertIsNotNone(att.check_in_time)
        self.assertIn(att.status, [Attendance.Status.PRESENT, Attendance.Status.LATE])

    def test_employee_can_check_out(self):
        today = timezone.localdate()
        att = Attendance.objects.create(
            employee=self.employee,
            date=today,
            status=Attendance.Status.PRESENT,
            check_in_time=time(8, 55),
        )
        self.client.force_login(self.emp_user)
        response = self.client.post(
            reverse("attendance:mark"),
            {"action": "check_out", "next": reverse("home")},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        att.refresh_from_db()
        self.assertIsNotNone(att.check_out_time)

    def test_admin_and_rh_see_arrival_and_departure_in_dashboard(self):
        today = timezone.localdate()
        Attendance.objects.create(
            employee=self.employee,
            date=today,
            status=Attendance.Status.PRESENT,
            check_in_time=time(8, 45),
            check_out_time=time(17, 30),
        )
        # Check as Admin
        self.client.force_login(self.admin_user)
        resp_admin = self.client.get(reverse("attendance:dashboard"))
        self.assertEqual(resp_admin.status_code, 200)
        self.assertContains(resp_admin, "08:45")
        self.assertContains(resp_admin, "17:30")

        # Check as RH
        self.client.force_login(self.rh_user)
        resp_rh = self.client.get(reverse("attendance:dashboard"))
        self.assertEqual(resp_rh.status_code, 200)
        self.assertContains(resp_rh, "08:45")
        self.assertContains(resp_rh, "17:30")

    def test_admin_can_mark_employee_check_out(self):
        today = timezone.localdate()
        att = Attendance.objects.create(
            employee=self.employee,
            date=today,
            status=Attendance.Status.PRESENT,
            check_in_time=time(9, 0),
        )
        self.client.force_login(self.admin_user)
        response = self.client.post(
            reverse("attendance:mark"),
            {"action": "check_out", "employee_id": self.employee.id, "date": str(today)},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        att.refresh_from_db()
        self.assertIsNotNone(att.check_out_time)

    def test_add_leave_with_document(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from leaves.models import LeaveRequest, LeaveType
        from organization.models import Document

        leave_type = LeaveType.objects.create(name="Congé Test", annual_days=20)
        rh_emp = Employee.objects.create(
            user=self.rh_user,
            matricule="RH-EMP",
            first_name="RH",
            last_name="Manager",
            hire_date=date(2024, 1, 1),
            base_salary=3000.00,
            is_active=True,
        )

        self.client.force_login(self.rh_user)
        dummy_file = SimpleUploadedFile("certificat.pdf", b"dummy content", content_type="application/pdf")
        response = self.client.post(
            reverse("attendance:add_leave"),
            {
                "employee_id": rh_emp.id,
                "leave_type_id": leave_type.id,
                "start_date": "2026-12-01",
                "end_date": "2026-12-03",
                "reason": "Repos",
                "justificatif": dummy_file,
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        lr = LeaveRequest.objects.get(employee=rh_emp, start_date=date(2026, 12, 1))
        self.assertEqual(lr.days_count, 3)
        self.assertTrue(Document.objects.filter(employee=rh_emp).exists())

    def test_employee_can_access_pointage_page_and_add_with_notes(self):
        self.client.force_login(self.emp_user)
        get_resp = self.client.get(reverse("attendance:dashboard"))
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, "Mon Pointage")
        self.assertContains(get_resp, "Pointer mon arrivée")

        post_resp = self.client.post(
            reverse("attendance:mark"),
            {"notes": "Télétravail", "next": reverse("attendance:dashboard")},
            follow=True,
        )
        self.assertEqual(post_resp.status_code, 200)
        att = Attendance.objects.get(employee=self.employee, date=timezone.localdate())
        self.assertEqual(att.notes, "Télétravail")
        self.assertContains(post_resp, "Télétravail")
        self.assertContains(post_resp, "Pointer mon départ")

    def test_ajouter_conge_hidden_for_admin_visible_for_rh(self):
        self.client.force_login(self.admin_user)
        resp_admin = self.client.get(reverse("attendance:dashboard"))
        self.assertEqual(resp_admin.status_code, 200)
        self.assertNotContains(resp_admin, 'data-bs-target="#addLeaveModal"')

        self.client.force_login(self.rh_user)
        resp_rh = self.client.get(reverse("attendance:dashboard"))
        self.assertEqual(resp_rh.status_code, 200)
        self.assertContains(resp_rh, 'data-bs-target="#addLeaveModal"')
        self.assertContains(resp_rh, "Ajouter congé")

    def test_manager_sees_all_employees_in_headed_department(self):
        mgr_user = User.objects.create_user(
            username="mgr_test", password="Password123!", role="MANAGER"
        )
        # Cas fréquent : le manager est head du département mais son propre champ department est None
        mgr_emp = Employee.objects.create(
            user=mgr_user,
            matricule="MGR-TEST",
            first_name="Karim",
            last_name="Chef",
            department=None,
            hire_date=date(2023, 1, 1),
            base_salary=3200.00,
            is_active=True,
        )
        self.dept.head = mgr_emp
        self.dept.save(update_fields=["head"])

        absent_emp_user = User.objects.create_user(
            username="emp_absent", password="Password123!", role="EMPLOYE"
        )
        absent_emp = Employee.objects.create(
            user=absent_emp_user,
            matricule="EMP-ABS",
            first_name="Sonia",
            last_name="Absente",
            department=self.dept,
            hire_date=date(2024, 2, 1),
            base_salary=1800.00,
            is_active=True,
        )

        today = timezone.localdate()
        Attendance.objects.create(
            employee=self.employee,
            date=today,
            status=Attendance.Status.PRESENT,
            check_in_time=time(8, 50),
            check_out_time=time(17, 5),
        )

        self.client.force_login(mgr_user)
        resp = self.client.get(reverse("attendance:dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, self.dept.name)
        self.assertContains(resp, self.employee.full_name)
        self.assertContains(resp, "08:50")
        self.assertContains(resp, "17:05")
        self.assertContains(resp, absent_emp.full_name)

        # RH qui filtre par département voit aussi le responsable et les employés
        self.client.force_login(self.rh_user)
        resp_filter = self.client.get(reverse("attendance:dashboard"), {"department": self.dept.id})
        self.assertEqual(resp_filter.status_code, 200)
        self.assertContains(resp_filter, mgr_emp.full_name)
        self.assertContains(resp_filter, self.employee.full_name)
        self.assertContains(resp_filter, absent_emp.full_name)


