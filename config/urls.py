from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from accounts.views import PasswordChangeView, RateLimitedLoginView, home

urlpatterns = [
    # Page de connexion à la racine : http://127.0.0.1:8000/
    path("", RateLimitedLoginView.as_view(), name="login"),
    path("connexion/", RateLimitedLoginView.as_view()),
    path("login/", RateLimitedLoginView.as_view()),
    # Espace de travail / Tableau de bord par rôle
    path("dashboard/", home, name="home"),
    # Déconnexion et mot de passe
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("logout/", auth_views.LogoutView.as_view()),
    path("mot-de-passe/", PasswordChangeView.as_view(), name="password_change"),
    # Modules applicatifs
    path("organisation/", include("organization.urls")),
    path("administration/", include("administration.urls")),
    path("pointage/", include("attendance.urls")),
    path("conges/", include("leaves.urls")),
    path("paie/", include("payroll.urls")),
    path("recrutement/", include("recruitment.urls")),
    path("django-admin/", admin.site.urls),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

