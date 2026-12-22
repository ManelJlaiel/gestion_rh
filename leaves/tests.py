from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class LeaveListAccessTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("adm_leave", "adm@example.com", "Pass123!")
        self.rh = User.objects.create_user("rh_leave", password="Pass123!", role=User.Role.RH)

    def test_ajouter_conge_hidden_for_admin_visible_for_rh(self):
        self.client.force_login(self.admin)
        resp_admin = self.client.get(reverse("leaves:leave_list"))
        self.assertEqual(resp_admin.status_code, 200)
        self.assertNotContains(resp_admin, "Ajouter congé")

        self.client.force_login(self.rh)
        resp_rh = self.client.get(reverse("leaves:leave_list"))
        self.assertEqual(resp_rh.status_code, 200)
        self.assertContains(resp_rh, "Ajouter congé")
