"""Logique métier : détection des incidents, escalade et notifications."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from .models import Action, Incident, Mesure, Notification, Parametre

User = get_user_model()
NOMS_ROLES = {"admin": "Administrateur", "sup1": "Superviseur 1", "sup2": "Superviseur 2", "sup3": "Superviseur 3"}


# ------------------------------------------------------------------ rôles
def role_de(user):
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser:
        return "admin"
    profil = getattr(user, "profil", None)
    return profil.role if profil else None


def utilisateurs_du_role(*roles):
    q = Q(profil__role__in=[r for r in roles if r != "admin"])
    if "admin" in roles:
        q |= Q(is_superuser=True) | Q(profil__role="admin")
    return User.objects.filter(q, is_active=True).distinct()


def participants(incident):
    """Qui doit suivre cet incident : superviseurs jusqu'au niveau atteint + administrateurs."""
    roles = ["admin"] + [f"sup{n}" for n in range(1, incident.niveau + 1)]
    return utilisateurs_du_role(*roles)


def nom_complet(user):
    return (user.get_full_name() or user.username) + f" ({NOMS_ROLES.get(role_de(user), 'sans rôle')})"


def notifier(users, incident, message):
    Notification.objects.bulk_create([Notification(user=u, incident=incident, message=message) for u in users])
    return len(users)


def journaliser(incident, texte, user=None, type="systeme", lieu="", date=None):
    return Action.objects.create(incident=incident, user=user, type=type, commentaire=texte,
                                 lieu=lieu, date=date or timezone.now())


# ------------------------------------------------------------------ détection
def est_hors_plage(temperature, p=None):
    p = p or Parametre.get()
    return temperature < p.temp_min or temperature > p.temp_max


def traiter_mesure(m):
    """Appelée à chaque mesure reçue. Renvoie (statut 0/1/2, incident ou None, [événements])."""
    p = Parametre.get()
    evenements = []
    inc = Incident.objects.filter(capteur_id=m.capteur_id, date_fin__isnull=True).first()

    if est_hors_plage(m.temperature, p):
        if inc is None:
            sens = "chaud" if m.temperature > p.temp_max else "froid"
            inc = Incident.objects.create(
                capteur_id=m.capteur_id, sens=sens, statut=1, niveau=1, date_debut=m.date_mesure,
                temp_max=m.temperature, temp_min=m.temperature)
            journaliser(inc, f"Incident ouvert : {m.temperature} °C ({sens}), plage normale {p.temp_min}–{p.temp_max} °C.",
                        date=m.date_mesure)
            n = notifier(utilisateurs_du_role("sup1"), inc,
                         f"🚨 Nouvel incident #{inc.pk} sur {m.capteur_id} : {m.temperature} °C")
            evenements.append(f"Incident #{inc.pk} ouvert, {n} notification(s) au Superviseur 1")
            statut = 1
        else:
            inc.statut = 2
            inc.nb_mesures += 1
            inc.temp_max = max(inc.temp_max, m.temperature)
            inc.temp_min = min(inc.temp_min, m.temperature)
            inc.save()
            statut = 2
    else:
        statut = 0
        if inc is not None:
            inc.date_fin = m.date_mesure
            inc.save()
            journaliser(inc, f"Température revenue à la normale ({m.temperature} °C). Incident clôturé "
                             f"après {inc.duree_minutes} min.", date=m.date_mesure)
            notifier(participants(inc), inc, f"✅ Incident #{inc.pk} clôturé après {inc.duree_minutes} min")
            evenements.append(f"Incident #{inc.pk} clôturé")
            inc = None

    Mesure.objects.filter(pk=m.pk).update(statut=statut)
    m.statut = statut
    evenements += verifier_escalades()
    return statut, inc, evenements


# ------------------------------------------------------------------ escalade
def verifier_escalades(maintenant=None):
    """Escalade selon la durée : Sup1 -> Sup2 (après 1 h) -> Sup3 + Admin (après 3 h). Idempotent."""
    p = Parametre.get()
    maintenant = maintenant or timezone.now()
    evenements = []
    for inc in Incident.objects.filter(date_fin__isnull=True):
        minutes = int((maintenant - inc.date_debut).total_seconds() // 60)
        for niveau, delai, roles in ((2, p.delai_sup2_minutes, ["sup2"]), (3, p.delai_sup3_minutes, ["sup3", "admin"])):
            if inc.niveau < niveau and minutes >= delai:
                inc.niveau = niveau
                inc.save()
                msg = f"⏫ Incident #{inc.pk} ({inc.capteur_id}) toujours actif après {minutes} min : escalade niveau {niveau}"
                journaliser(inc, f"Escalade niveau {niveau} : alerte envoyée à {', '.join(NOMS_ROLES[r] for r in roles)}.")
                n = notifier(utilisateurs_du_role(*roles), inc, msg)
                evenements.append(f"Escalade niveau {niveau} de l'incident #{inc.pk} ({n} notification(s))")
        if not inc.alerte_max_envoyee and minutes >= p.duree_max_heures * 60:
            inc.alerte_max_envoyee = True
            inc.save()
            journaliser(inc, f"Durée maximale de {p.duree_max_heures} h dépassée.")
            notifier(participants(inc), inc, f"🔥 Incident #{inc.pk} : durée maximale de {p.duree_max_heures} h dépassée !")
            evenements.append(f"Incident #{inc.pk} : durée maximale dépassée")
    return evenements


# ------------------------------------------------------------------ pointage / commentaires
def enregistrer_action(incident, user, type, lieu="", commentaire=""):
    action = journaliser(incident, commentaire, user=user, type=type, lieu=lieu)
    qui = nom_complet(user)
    texte = {
        "recu": f"👀 {qui} a bien reçu l'alerte de l'incident #{incident.pk}",
        "traitement": f"🛠️ {qui} traite l'incident #{incident.pk}",
        "traite": f"✔️ {qui} a terminé le traitement de l'incident #{incident.pk}",
        "commentaire": f"💬 {qui} a commenté l'incident #{incident.pk}",
    }[type]
    if lieu:
        texte += f" · lieu : {lieu}"
    notifier(participants(incident).exclude(pk=user.pk), incident, texte)
    return action


def peut_agir(user, incident):
    role = role_de(user)
    if role == "admin":
        return True
    return role in ("sup1", "sup2", "sup3") and int(role[-1]) <= incident.niveau
