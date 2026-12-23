from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import path, include
from monitoring import vues_app as v
from monitoring.views import dashboard, historique

urlpatterns = [
    path("", dashboard, name="dashboard"),
    path("historique/", historique, name="historique"),
    path("incidents/", v.page_incidents, name="incidents"),
    path("incidents/<int:pk>/", v.page_incident, name="incident"),
    path("utilisateurs/", v.page_utilisateurs, name="utilisateurs"),
    path("testeur/", v.page_testeur, name="testeur"),
    path("login/", v.Connexion.as_view(), name="login"),
    path("logout/", LogoutView.as_view(next_page="/login/"), name="logout"),
    path("admin/", admin.site.urls),
    path("api/", include("monitoring.urls")),
]
