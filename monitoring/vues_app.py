"""Incidents, utilisateurs/rôles, notifications, pointage et testeur."""
import json
from datetime import timedelta
from functools import wraps

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import incidents as logique
from .models import ROLES, Action, Incident, Mesure, Notification, Parametre, Profil
from .views import _parse

User = get_user_model()
LOGIN = "/login/"


# ------------------------------------------------------------------ helpers
class Connexion(LoginView):
    template_name = "monitoring/login.html"
    redirect_authenticated_user = True

    def get_default_redirect_url(self):
        return "/"


def reserve_admin(vue):
    """Page/API réservée à l'administrateur."""
    @wraps(vue)
    @login_required(login_url=LOGIN)
    def enveloppe(request, *a, **kw):
        if logique.role_de(request.user) != "admin":
            return JsonResponse({"erreur": "Réservé à l'administrateur."}, status=403)
        return vue(request, *a, **kw)
    return enveloppe


def corps_json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


def iso(d):
    return timezone.localtime(d).isoformat() if d else None


def dict_incident(i, detail=False):
    p = Parametre.get()
    d = {
        "id": i.id, "capteur_id": i.capteur_id, "sens": i.sens, "statut": i.statut,
        "libelle_statut": i.libelle_statut, "ouvert": i.ouvert, "niveau": i.niveau,
        "date_debut": iso(i.date_debut), "date_fin": iso(i.date_fin), "duree_minutes": i.duree_minutes,
        "temp_max": i.temp_max, "temp_min": i.temp_min, "nb_mesures": i.nb_mesures,
        "depasse_max": i.duree_minutes >= p.duree_max_heures * 60,
    }
    if detail:
        d["plage"] = {"min": p.temp_min, "max": p.temp_max}
        d["duree_max_heures"] = p.duree_max_heures
        d["actions"] = [{
            "id": a.id, "type": a.type, "libelle": a.get_type_display(), "date": iso(a.date),
            "auteur": logique.nom_complet(a.user) if a.user else "Système",
            "lieu": a.lieu, "commentaire": a.commentaire,
        } for a in i.actions.select_related("user", "user__profil")]
    return d


def incidents_filtres(params):
    qs = Incident.objects.all()
    debut, fin = _parse(params.get("debut")), _parse(params.get("fin"), fin=True)
    if debut:
        qs = qs.filter(date_debut__gte=debut)
    if fin:
        qs = qs.filter(date_debut__lte=fin)
    if params.get("capteur"):
        qs = qs.filter(capteur_id=params["capteur"])
    etat = params.get("etat")
    if etat == "ouvert":
        qs = qs.filter(date_fin__isnull=True)
    elif etat == "clos":
        qs = qs.filter(date_fin__isnull=False)
    elif etat in ("1", "2"):
        qs = qs.filter(date_fin__isnull=True, statut=int(etat))
    return qs


# ------------------------------------------------------------------ pages
@login_required(login_url=LOGIN)
def page_incidents(request):
    return render(request, "monitoring/incidents.html")


@login_required(login_url=LOGIN)
def page_incident(request, pk):
    get_object_or_404(Incident, pk=pk)
    return render(request, "monitoring/incident_detail.html", {"incident_id": pk})


@login_required(login_url=LOGIN)
def page_utilisateurs(request):
    if logique.role_de(request.user) != "admin":
        return render(request, "monitoring/interdit.html", status=403)
    return render(request, "monitoring/utilisateurs.html", {"roles": ROLES, "roles_json": json.dumps(ROLES)})


@login_required(login_url=LOGIN)
def page_testeur(request):
    if logique.role_de(request.user) != "admin":
        return render(request, "monitoring/interdit.html", status=403)
    p = Parametre.get()
    return render(request, "monitoring/testeur.html", {"p": p})


# ------------------------------------------------------------------ API incidents
@login_required(login_url=LOGIN)
def api_incidents(request):
    logique.verifier_escalades()
    qs = incidents_filtres(request.GET)
    liste = list(qs[:500])
    return JsonResponse({
        "total": len(liste),
        "ouverts": sum(1 for i in liste if i.ouvert),
        "clotures": sum(1 for i in liste if not i.ouvert),
        "incidents": [dict_incident(i) for i in liste],
    })


@login_required(login_url=LOGIN)
def api_incident(request, pk):
    logique.verifier_escalades()
    i = get_object_or_404(Incident, pk=pk)
    d = dict_incident(i, detail=True)
    d["peut_agir"] = logique.peut_agir(request.user, i)
    d["moi"] = logique.role_de(request.user)
    return JsonResponse(d)


@login_required(login_url=LOGIN)
def api_incident_action(request, pk):
    if request.method != "POST":
        return JsonResponse({"erreur": "POST uniquement"}, status=405)
    i = get_object_or_404(Incident, pk=pk)
    if not logique.peut_agir(request.user, i):
        return JsonResponse({"erreur": "Vous n'êtes pas concerné par cet incident (pas encore escaladé jusqu'à vous)."}, status=403)
    data = corps_json(request)
    type_ = data.get("type")
    if type_ not in ("recu", "traitement", "traite", "commentaire"):
        return JsonResponse({"erreur": "type invalide"}, status=400)
    commentaire, lieu = (data.get("commentaire") or "").strip(), (data.get("lieu") or "").strip()
    if type_ == "commentaire" and not commentaire:
        return JsonResponse({"erreur": "Commentaire vide"}, status=400)
    logique.enregistrer_action(i, request.user, type_, lieu=lieu, commentaire=commentaire)
    return JsonResponse({"ok": True})


@login_required(login_url=LOGIN)
def api_calendrier(request):
    """Nombre d'incidents par jour pour un mois : ?mois=2026-12"""
    mois = request.GET.get("mois") or timezone.localtime().strftime("%Y-%m")
    try:
        annee, m = (int(x) for x in mois.split("-"))
        debut = timezone.make_aware(timezone.datetime(annee, m, 1))
        fin = timezone.make_aware(timezone.datetime(annee + (m == 12), m % 12 + 1, 1))
    except (ValueError, TypeError):
        return JsonResponse({"erreur": "mois invalide (AAAA-MM)"}, status=400)
    jours = {}
    for i in Incident.objects.filter(date_debut__gte=debut, date_debut__lt=fin):
        cle = timezone.localtime(i.date_debut).strftime("%Y-%m-%d")
        j = jours.setdefault(cle, {"total": 0, "ouverts": 0})
        j["total"] += 1
        j["ouverts"] += 1 if i.ouvert else 0
    return JsonResponse({"mois": mois, "jours": jours})


@login_required(login_url=LOGIN)
def api_incidents_export(request):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    qs = incidents_filtres(request.GET).order_by("date_debut")
    wb = Workbook()
    ws = wb.active
    ws.title = "Incidents"
    ws.append(["ID", "Capteur", "Type", "Statut", "Début", "Fin", "Durée (min)", "Temp. max (°C)",
               "Temp. min (°C)", "Mesures hors plage", "Niveau d'escalade", "Dépasse la durée max"])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1E3A5F")
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    fmt = lambda d: timezone.localtime(d).strftime("%d/%m/%Y %H:%M") if d else "En cours"
    for i in qs:
        ws.append([i.id, i.capteur_id, i.sens.capitalize(), i.libelle_statut, fmt(i.date_debut), fmt(i.date_fin),
                   i.duree_minutes, i.temp_max, i.temp_min, i.nb_mesures, i.niveau,
                   "Oui" if i.depasse_max else "Non"])
        if i.ouvert:
            for c in ws[ws.max_row]:
                c.fill = PatternFill("solid", fgColor="FEE2E2")
    for n, w in enumerate([6, 14, 9, 12, 17, 17, 12, 14, 14, 16, 16, 18], 1):
        ws.column_dimensions[get_column_letter(n)].width = w
    ws.freeze_panes = "A2"

    j = wb.create_sheet("Journal")
    j.append(["Incident", "Date", "Auteur", "Action", "Lieu", "Commentaire"])
    for c in j[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1E3A5F")
    for a in Action.objects.filter(incident__in=qs).select_related("user").order_by("incident_id", "date"):
        j.append([a.incident_id, fmt(a.date), logique.nom_complet(a.user) if a.user else "Système",
                  a.get_type_display(), a.lieu, a.commentaire])
    for n, w in enumerate([9, 17, 30, 26, 22, 70], 1):
        j.column_dimensions[get_column_letter(n)].width = w

    rep = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    rep["Content-Disposition"] = f'attachment; filename="incidents_{timezone.localtime():%Y%m%d_%H%M}.xlsx"'
    wb.save(rep)
    return rep


# ------------------------------------------------------------------ notifications
@login_required(login_url=LOGIN)
def api_notifications(request):
    logique.verifier_escalades()   # l'escalade se met à jour même si aucune mesure n'arrive
    mes = Notification.objects.filter(user=request.user)
    return JsonResponse({
        "non_lues": mes.filter(lue=False).count(),
        "incidents_ouverts": Incident.objects.filter(date_fin__isnull=True).count(),
        "notifications": [{"id": n.id, "message": n.message, "lue": n.lue, "incident": n.incident_id,
                           "date": iso(n.date)} for n in mes[:15]],
    })


@login_required(login_url=LOGIN)
def api_notifications_lire(request):
    if request.method != "POST":
        return JsonResponse({"erreur": "POST uniquement"}, status=405)
    data = corps_json(request)
    qs = Notification.objects.filter(user=request.user, lue=False)
    if data.get("id"):
        qs = qs.filter(pk=data["id"])
    qs.update(lue=True)
    return JsonResponse({"ok": True})


# ------------------------------------------------------------------ utilisateurs (admin)
def dict_user(u):
    return {"id": u.id, "username": u.username, "nom": u.get_full_name(), "email": u.email,
            "actif": u.is_active, "role": logique.role_de(u), "super": u.is_superuser}


@reserve_admin
def api_utilisateurs(request):
    if request.method == "POST":
        d = corps_json(request)
        username, mdp, role = (d.get("username") or "").strip(), d.get("password") or "", d.get("role")
        if not username or len(mdp) < 4 or role not in dict(ROLES):
            return JsonResponse({"erreur": "Identifiant, mot de passe (4 caractères min.) et rôle valide requis."}, status=400)
        if User.objects.filter(username=username).exists():
            return JsonResponse({"erreur": "Cet identifiant existe déjà."}, status=400)
        u = User.objects.create_user(username=username, password=mdp, first_name=(d.get("nom") or "").strip())
        Profil.objects.create(user=u, role=role)
        return JsonResponse(dict_user(u), status=201)
    return JsonResponse({"utilisateurs": [dict_user(u) for u in User.objects.order_by("username")]})


@reserve_admin
def api_utilisateur(request, pk):
    u = get_object_or_404(User, pk=pk)
    if request.method == "DELETE":
        if u == request.user:
            return JsonResponse({"erreur": "Vous ne pouvez pas supprimer votre propre compte."}, status=400)
        u.delete()
        return JsonResponse({"ok": True})
    if request.method == "POST":
        d = corps_json(request)
        if "nom" in d:
            u.first_name = (d["nom"] or "").strip()
        if d.get("password"):
            if len(d["password"]) < 4:
                return JsonResponse({"erreur": "Mot de passe trop court."}, status=400)
            u.set_password(d["password"])
        if "actif" in d:
            if u == request.user and not d["actif"]:
                return JsonResponse({"erreur": "Vous ne pouvez pas désactiver votre propre compte."}, status=400)
            u.is_active = bool(d["actif"])
        u.save()
        if d.get("role"):
            if d["role"] not in dict(ROLES):
                return JsonResponse({"erreur": "Rôle invalide."}, status=400)
            if u == request.user and not u.is_superuser and d["role"] != "admin":
                return JsonResponse({"erreur": "Vous ne pouvez pas retirer votre propre rôle d'administrateur."}, status=400)
            Profil.objects.update_or_create(user=u, defaults={"role": d["role"]})
        u.refresh_from_db()
        return JsonResponse(dict_user(u))
    return JsonResponse(dict_user(u))


# ------------------------------------------------------------------ testeur (Postman)
SCENARIOS = {"normal": 23.0, "chaud": 34.0, "froid": 10.0}


@csrf_exempt
def api_testeur(request):
    """
    POST /api/tester/   (Postman, JSON)
      {"scenario": "chaud" | "froid" | "normal"}        ou   {"temperature": 35.5, "humidite": 50}
      {"capteur_id": "capteur_test"}                    (facultatif)
      {"avancer_minutes": 65}                           (facultatif : simule le temps qui passe
                                                         avant l'envoi, pour tester l'escalade)
    GET    /api/tester/ -> mode d'emploi          DELETE /api/tester/ -> supprime les données de test
    """
    if request.method == "GET":
        p = Parametre.get()
        return JsonResponse({
            "usage": "POST JSON : {scenario|temperature, humidite, capteur_id, avancer_minutes}",
            "scenarios": SCENARIOS, "plage": [p.temp_min, p.temp_max],
            "delais_escalade_minutes": {"sup2": p.delai_sup2_minutes, "sup3": p.delai_sup3_minutes},
            "statuts": {"0": "normal", "1": "nouvel incident", "2": "incident persistant"},
            "capteur_par_defaut": "capteur_test",
        })

    if request.method == "DELETE":
        capteur = request.GET.get("capteur_id", "capteur_test")
        if not capteur.startswith("capteur_test"):
            return JsonResponse({"erreur": "Seuls les capteurs 'capteur_test...' peuvent être supprimés."}, status=400)
        n_inc = Incident.objects.filter(capteur_id=capteur).delete()[0]
        n_mes = Mesure.objects.filter(capteur_id=capteur).delete()[0]
        return JsonResponse({"supprime": {"mesures": n_mes, "incidents_et_liés": n_inc}})

    if request.method != "POST":
        return JsonResponse({"erreur": "GET, POST ou DELETE"}, status=405)

    d = corps_json(request)
    capteur = d.get("capteur_id") or "capteur_test"
    evenements = []

    try:
        avance = int(d.get("avancer_minutes") or 0)
    except (TypeError, ValueError):
        return JsonResponse({"erreur": "avancer_minutes doit être un entier"}, status=400)
    if avance:   # on recule le début de l'incident ouvert = le temps a "avancé"
        for inc in Incident.objects.filter(capteur_id=capteur, date_fin__isnull=True):
            inc.date_debut -= timedelta(minutes=avance)
            inc.save()
        evenements += logique.verifier_escalades()

    temperature = d.get("temperature")
    if temperature is None and d.get("scenario"):
        temperature = SCENARIOS.get(d["scenario"])
        if temperature is None:
            return JsonResponse({"erreur": f"scenario inconnu. Choix : {list(SCENARIOS)}"}, status=400)
    if temperature is None:
        if not avance:
            return JsonResponse({"erreur": "Donnez 'scenario' ou 'temperature' (ou 'avancer_minutes')."}, status=400)
        inc = Incident.objects.filter(capteur_id=capteur, date_fin__isnull=True).first()
        return JsonResponse({"mesure": None, "incident": dict_incident(inc) if inc else None, "evenements": evenements})
    try:
        temperature = float(temperature)
        humidite = float(d.get("humidite", 50))
    except (TypeError, ValueError):
        return JsonResponse({"erreur": "temperature/humidite doivent être des nombres"}, status=400)

    m = Mesure.objects.create(capteur_id=capteur, temperature=temperature, humidite=humidite)
    statut, inc, ev = logique.traiter_mesure(m)
    return JsonResponse({
        "mesure": {"id": m.id, "capteur_id": capteur, "temperature": temperature, "humidite": humidite},
        "statut": statut,
        "statut_libelle": {0: "normal", 1: "nouvel incident", 2: "incident persistant"}[statut],
        "incident": dict_incident(inc) if inc else None,
        "evenements": evenements + ev,
    }, status=201)
