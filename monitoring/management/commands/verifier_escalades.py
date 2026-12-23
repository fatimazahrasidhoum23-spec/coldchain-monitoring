"""Optionnel : python manage.py verifier_escalades  (a lancer en boucle si personne n'ouvre l'application)."""
from django.core.management.base import BaseCommand
from monitoring.incidents import verifier_escalades


class Command(BaseCommand):
    help = "Verifie les escalades des incidents ouverts."

    def handle(self, *a, **o):
        for e in verifier_escalades():
            self.stdout.write(e)
        self.stdout.write("OK")
