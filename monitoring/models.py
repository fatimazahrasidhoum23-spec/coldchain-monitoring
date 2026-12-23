from django.conf import settings
from django.db import models
from django.utils import timezone


class Mesure(models.Model):
    capteur_id = models.CharField(max_length=50)
    temperature = models.FloatField()
    humidite = models.FloatField()
    date_mesure = models.DateTimeField(auto_now_add=True, db_index=True)
    # 0 = normal, 1 = nouvel incident, 2 = incident persistant (calculé par le serveur)
    statut = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-date_mesure"]

    def __str__(self):
        return f"{self.capteur_id} | {self.temperature}°C | {self.humidite}%"


class Parametre(models.Model):
    """Configuration du monitoring (une seule ligne, modifiable dans l'admin)."""
    temp_min = models.FloatField(default=16, verbose_name="Température minimale (°C)")
    temp_max = models.FloatField(default=30, verbose_name="Température maximale (°C)")
    intervalle_secondes = models.PositiveIntegerField(
        default=1200,
        verbose_name="Intervalle entre deux mesures (secondes)",
        help_text="1200 = 20 minutes. Mettre 10 pour la démo avec l'ESP8266.",
    )

    delai_sup2_minutes = models.PositiveIntegerField(
        default=60, verbose_name="Appel du Superviseur 2 après (minutes)")
    delai_sup3_minutes = models.PositiveIntegerField(
        default=180, verbose_name="Appel du Superviseur 3 après (minutes)")
    duree_max_heures = models.PositiveIntegerField(
        default=10, verbose_name="Durée maximale d'un incident (heures)")

    class Meta:
        verbose_name = "Paramètres du monitoring"
        verbose_name_plural = "Paramètres du monitoring"

    def __str__(self):
        return f"Plage {self.temp_min}°C → {self.temp_max}°C, mesure toutes les {self.intervalle_secondes}s"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj



ROLES = [("admin", "Administrateur"), ("sup1", "Superviseur 1"), ("sup2", "Superviseur 2"), ("sup3", "Superviseur 3")]


class Profil(models.Model):
    """Rôle d'un utilisateur (le superuser Django est automatiquement Administrateur)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil")
    role = models.CharField(max_length=10, choices=ROLES, default="sup1")

    def __str__(self):
        return f"{self.user} ({self.get_role_display()})"


class Incident(models.Model):
    """Un incident = une période continue où la température est hors de la plage."""
    capteur_id = models.CharField(max_length=50, db_index=True)
    sens = models.CharField(max_length=5, default="chaud")          # chaud / froid
    statut = models.PositiveSmallIntegerField(default=1)            # 1 = nouveau, 2 = persistant
    niveau = models.PositiveSmallIntegerField(default=1)            # niveau d'escalade atteint (1, 2, 3)
    date_debut = models.DateTimeField(db_index=True)
    date_fin = models.DateTimeField(null=True, blank=True)          # vide = incident encore ouvert
    temp_max = models.FloatField()                                  # température la plus haute pendant l'incident
    temp_min = models.FloatField()                                  # température la plus basse pendant l'incident
    nb_mesures = models.PositiveIntegerField(default=1)
    alerte_max_envoyee = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date_debut"]

    def __str__(self):
        return f"Incident #{self.pk} {self.capteur_id} ({self.libelle_statut})"

    @property
    def ouvert(self):
        return self.date_fin is None

    @property
    def libelle_statut(self):
        if self.date_fin:
            return "Clôturé"
        return "Nouveau" if self.statut == 1 else "Persistant"

    @property
    def duree_minutes(self):
        fin = self.date_fin or timezone.now()
        return max(0, int((fin - self.date_debut).total_seconds() // 60))

    @property
    def depasse_max(self):
        return self.duree_minutes >= Parametre.get().duree_max_heures * 60


class Action(models.Model):
    """Journal d'un incident : pointage des superviseurs, commentaires et événements système."""
    TYPES = [
        ("recu", "A bien reçu l'alerte"),
        ("traitement", "En cours de traitement"),
        ("traite", "Traitement terminé"),
        ("commentaire", "Commentaire"),
        ("systeme", "Système"),
    ]
    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name="actions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    type = models.CharField(max_length=15, choices=TYPES)
    lieu = models.CharField(max_length=120, blank=True)       # où le superviseur se trouve / se rend
    commentaire = models.TextField(blank=True)
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["date", "id"]


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    incident = models.ForeignKey(Incident, null=True, blank=True, on_delete=models.CASCADE)
    message = models.CharField(max_length=300)
    lue = models.BooleanField(default=False)
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-date", "-id"]
