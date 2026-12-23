from datetime import datetime

from django.db.models import Avg, Count, Max, Min, Q
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import generics
from rest_framework.decorators import api_view
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import incidents
from .models import Mesure, Parametre
from .serializers import MesureSerializer


# ---------------------------------------------------------------- filtres
def _parse(valeur, fin=False):
    """Accepte '2026-11-04', '2026-11-04T14:30' ou une date ISO complete."""
    if not valeur:
        return None
    valeur = valeur.strip().replace(" ", "+")  # le '+' du fuseau devient un espace dans l'URL
    d = parse_date(valeur) if len(valeur) == 10 else None
    if d is not None:  # date seule -> debut ou fin de journee
        dt = datetime.combine(d, datetime.max.time() if fin else datetime.min.time())
    else:
        try:
            dt = parse_datetime(valeur)
        except ValueError:
            dt = None
        if dt is None:
            return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def mesures_filtrees(params):
    qs = Mesure.objects.all()
    debut = _parse(params.get("debut"))
    fin = _parse(params.get("fin"), fin=True)
    capteur = params.get("capteur")
    if debut:
        qs = qs.filter(date_mesure__gte=debut)
    if fin:
        qs = qs.filter(date_mesure__lte=fin)
    if capteur:
        qs = qs.filter(capteur_id=capteur)
    return qs


# ---------------------------------------------------------------- API
class MesureListCreate(generics.ListCreateAPIView):
    """
    GET  /api/mesures/   -> liste des mesures
         filtres : ?debut=2026-11-04T08:00&fin=2026-11-04T18:00&capteur=capteur_1&limit=50
    POST /api/mesures/   -> ajoute une mesure (ESP8266), renvoie 201 Created
    """
    serializer_class = MesureSerializer
    permission_classes = [AllowAny]
    authentication_classes = []  # pas de session -> pas de probleme CSRF pour l'ESP8266

    def perform_create(self, serializer):
        mesure = serializer.save()
        incidents.traiter_mesure(mesure)   # detecte / met a jour / cloture les incidents + escalade

    def get_queryset(self):
        qs = mesures_filtrees(self.request.query_params)
        limit = self.request.query_params.get("limit")
        if limit and limit.isdigit():
            qs = qs[: int(limit)]
        return qs


@api_view(["GET"])
def statistiques(request):
    """GET /api/stats/?debut=...&fin=...&capteur=...  -> min, max, moyenne, nombre."""
    p = Parametre.get()
    qs = mesures_filtrees(request.query_params)
    agg = qs.aggregate(
        nombre=Count("id"),
        temp_min=Min("temperature"), temp_max=Max("temperature"), temp_moy=Avg("temperature"),
        hum_min=Min("humidite"), hum_max=Max("humidite"), hum_moy=Avg("humidite"),
        hors_plage=Count("id", filter=Q(temperature__lt=p.temp_min) | Q(temperature__gt=p.temp_max)),
    )
    for cle in ("temp_moy", "hum_moy"):
        if agg[cle] is not None:
            agg[cle] = round(agg[cle], 2)
    agg["pourcentage_hors_plage"] = round(100 * agg["hors_plage"] / agg["nombre"], 1) if agg["nombre"] else 0
    return Response(agg)


@api_view(["GET"])
def etat(request):
    """GET /api/etat/ -> derniere mesure + parametres + temps restant avant la prochaine."""
    p = Parametre.get()
    derniere = Mesure.objects.first()
    capteurs = list(Mesure.objects.values_list("capteur_id", flat=True).distinct().order_by("capteur_id"))
    data = {
        "parametres": {
            "temp_min": p.temp_min,
            "temp_max": p.temp_max,
            "intervalle_secondes": p.intervalle_secondes,
        },
        "maintenant": timezone.now(),
        "capteurs": capteurs,
        "total_mesures": Mesure.objects.count(),
        "derniere": MesureSerializer(derniere).data if derniere else None,
    }
    return Response(data)


def export_excel(request):
    """GET /api/export/?debut=...&fin=...&capteur=...  -> fichier .xlsx"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    p = Parametre.get()
    qs = mesures_filtrees(request.GET).order_by("date_mesure")

    wb = Workbook()
    ws = wb.active
    ws.title = "Mesures"
    entete = ["ID", "Capteur", "Date", "Heure", "Température (°C)", "Humidité (%)", "Statut"]
    ws.append(entete)
    bleu = PatternFill("solid", fgColor="1E3A5F")
    rouge = PatternFill("solid", fgColor="FEE2E2")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = bleu
        cell.alignment = Alignment(horizontal="center")

    for m in qs:
        local = timezone.localtime(m.date_mesure)
        hors = m.temperature < p.temp_min or m.temperature > p.temp_max
        ws.append([
            m.id, m.capteur_id, local.strftime("%d/%m/%Y"), local.strftime("%H:%M:%S"),
            m.temperature, m.humidite, "Hors plage" if hors else "Normal",
        ])
        if hors:
            for cell in ws[ws.max_row]:
                cell.fill = rouge

    for i, largeur in enumerate([8, 14, 13, 11, 18, 15, 13], start=1):
        ws.column_dimensions[get_column_letter(i)].width = largeur
    ws.freeze_panes = "A2"

    # Feuille de statistiques
    s = wb.create_sheet("Statistiques")
    agg = qs.aggregate(n=Count("id"), tmin=Min("temperature"), tmax=Max("temperature"),
                       tmoy=Avg("temperature"), hmin=Min("humidite"), hmax=Max("humidite"),
                       hmoy=Avg("humidite"))
    lignes = [
        ("Période début", request.GET.get("debut") or "Toutes"),
        ("Période fin", request.GET.get("fin") or "Toutes"),
        ("Capteur", request.GET.get("capteur") or "Tous"),
        ("Plage normale", f"{p.temp_min} °C → {p.temp_max} °C"),
        ("Nombre de mesures", agg["n"]),
        ("Température min (°C)", agg["tmin"]),
        ("Température max (°C)", agg["tmax"]),
        ("Température moyenne (°C)", round(agg["tmoy"], 2) if agg["tmoy"] is not None else None),
        ("Humidité min (%)", agg["hmin"]),
        ("Humidité max (%)", agg["hmax"]),
        ("Humidité moyenne (%)", round(agg["hmoy"], 2) if agg["hmoy"] is not None else None),
    ]
    for ligne in lignes:
        s.append(ligne)
        s.cell(row=s.max_row, column=1).font = Font(bold=True)
    s.column_dimensions["A"].width = 28
    s.column_dimensions["B"].width = 26

    nom = "mesures_" + timezone.localtime().strftime("%Y%m%d_%H%M") + ".xlsx"
    rep = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    rep["Content-Disposition"] = f'attachment; filename="{nom}"'
    wb.save(rep)
    return rep


# ---------------------------------------------------------------- pages HTML
@login_required(login_url="/login/")
def dashboard(request):
    return render(request, "monitoring/dashboard.html")


@login_required(login_url="/login/")
def historique(request):
    return render(request, "monitoring/historique.html")
