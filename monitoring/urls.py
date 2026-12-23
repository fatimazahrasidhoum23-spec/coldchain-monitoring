from django.urls import path
from . import views, vues_app as v

urlpatterns = [
    path("mesures/", views.MesureListCreate.as_view(), name="mesures"),
    path("stats/", views.statistiques, name="stats"),
    path("etat/", views.etat, name="etat"),
    path("export/", views.export_excel, name="export"),

    path("incidents/", v.api_incidents),
    path("incidents/calendrier/", v.api_calendrier),
    path("incidents/export/", v.api_incidents_export),
    path("incidents/<int:pk>/", v.api_incident),
    path("incidents/<int:pk>/action/", v.api_incident_action),

    path("notifications/", v.api_notifications),
    path("notifications/lire/", v.api_notifications_lire),

    path("utilisateurs/", v.api_utilisateurs),
    path("utilisateurs/<int:pk>/", v.api_utilisateur),

    path("tester/", v.api_testeur),
]
