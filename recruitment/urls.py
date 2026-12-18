from django.urls import path
from . import views

app_name = "recruitment"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("offres/creer/", views.job_create, name="job_create"),
    path("offres/<int:pk>/", views.job_detail, name="job_detail"),
    path("offres/<int:pk>/modifier/", views.job_edit, name="job_edit"),
    path("offres/<int:pk>/supprimer/", views.job_delete, name="job_delete"),
    path("offres/<int:pk>/ajouter-candidat/", views.candidate_upload, name="candidate_upload"),
    path("candidats/<int:pk>/", views.candidate_profile_view, name="candidate_profile"),
    path("candidats/<int:pk>/approuver/", views.candidate_approve, name="candidate_approve"),
    path("candidats/<int:pk>/refuser/", views.candidate_reject, name="candidate_reject"),
    path("candidats/<int:pk>/supprimer/", views.candidate_delete, name="candidate_delete"),
]
