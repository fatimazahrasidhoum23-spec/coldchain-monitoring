"""
Génère des mesures simulées sur les derniers jours (une toutes les 20 minutes)
pour tester l'historique, les statistiques, les courbes et l'export Excel.

    python manage.py generer_donnees            -> 7 jours
    python manage.py generer_donnees --jours 3
"""
import math
import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from monitoring.models import Mesure


class Command(BaseCommand):
    help = "Génère des mesures simulées (cycle jour/nuit + quelques dépassements)."

    def add_arguments(self, parser):
        parser.add_argument("--jours", type=int, default=7)
        parser.add_argument("--capteur", default="capteur_sim")

    def handle(self, *args, **opts):
        maintenant = timezone.now()
        debut = maintenant - timedelta(days=opts["jours"])
        pas = timedelta(minutes=20)
        t = debut
        objets = []
        while t < maintenant:
            heure = timezone.localtime(t).hour + timezone.localtime(t).minute / 60
            # Cycle jour/nuit : ~20 °C la nuit, ~27 °C vers 15 h
            temp = 23.5 + 3.5 * math.sin((heure - 9) / 24 * 2 * math.pi) + random.gauss(0, 0.4)
            hum = 55 - 8 * math.sin((heure - 9) / 24 * 2 * math.pi) + random.gauss(0, 1.5)
            # Quelques dépassements aléatoires (~2 %)
            if random.random() < 0.02:
                temp += random.choice([9, -9])
            objets.append(Mesure(capteur_id=opts["capteur"], temperature=round(temp, 1), humidite=round(hum, 1)))
            t += pas

        crees = Mesure.objects.bulk_create(objets)
        # auto_now_add impose la date actuelle : on remet les bonnes dates ensuite
        t = debut
        for m in crees:
            m.date_mesure = t
            t += pas
        Mesure.objects.bulk_update(crees, ["date_mesure"])
        self.stdout.write(self.style.SUCCESS(f"{len(crees)} mesures simulées créées pour '{opts['capteur']}'."))
