from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .models import Incident, Notification, Parametre, Profil

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        Parametre.get()
        self.admin = User.objects.create_superuser("admin", password="pass1234")
        self.sup = {}
        for n in (1, 2, 3):
            u = User.objects.create_user(f"sup{n}", password="pass1234")
            Profil.objects.create(user=u, role=f"sup{n}")
            self.sup[n] = u

    def tester(self, **corps):
        r = self.client.post("/api/tester/", corps, content_type="application/json")
        return r.status_code, r.json()

    def nb(self, user):
        return Notification.objects.filter(user=user).count()


class IncidentTests(Base):
    def test_cycle_complet(self):
        # normal -> pas d'incident
        _, d = self.tester(scenario="normal")
        self.assertEqual(d["statut"], 0)
        self.assertEqual(Incident.objects.count(), 0)
        # chaud -> nouvel incident, Sup1 notifié seulement
        _, d = self.tester(scenario="chaud")
        self.assertEqual(d["statut"], 1)
        self.assertEqual((self.nb(self.sup[1]), self.nb(self.sup[2]), self.nb(self.sup[3])), (1, 0, 0))
        # encore chaud -> persistant, toujours un seul incident
        _, d = self.tester(scenario="chaud")
        self.assertEqual(d["statut"], 2)
        self.assertEqual(Incident.objects.count(), 1)
        # +65 min -> Sup2
        self.tester(avancer_minutes=65)
        self.assertEqual((self.nb(self.sup[2]), self.nb(self.sup[3])), (1, 0))
        # +120 min de plus (185 au total) -> Sup3 + admin
        self.tester(avancer_minutes=120)
        self.assertEqual(self.nb(self.sup[3]), 1)
        self.assertEqual(Incident.objects.get().niveau, 3)
        # idempotent : pas de doublon
        self.tester(avancer_minutes=1)
        self.assertEqual(self.nb(self.sup[2]), 1)
        # retour à la normale -> clôture
        _, d = self.tester(scenario="normal")
        self.assertEqual(d["statut"], 0)
        inc = Incident.objects.get()
        self.assertIsNotNone(inc.date_fin)
        self.assertGreaterEqual(inc.duree_minutes, 185)
        self.assertEqual(inc.temp_max, 34.0)

    def test_post_esp_declenche_incident(self):
        r = self.client.post("/api/mesures/", {"capteur_id": "esp1", "temperature": 40, "humidite": 30})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["statut"], 1)
        self.assertEqual(Incident.objects.filter(capteur_id="esp1").count(), 1)

    def test_pointage_et_droits(self):
        self.tester(scenario="chaud")
        inc = Incident.objects.get()
        # Sup2 ne peut pas agir avant escalade
        self.client.login(username="sup2", password="pass1234")
        r = self.client.post(f"/api/incidents/{inc.pk}/action/", {"type": "recu"}, content_type="application/json")
        self.assertEqual(r.status_code, 403)
        # Sup1 pointe : les autres participants sont prévenus
        self.client.login(username="sup1", password="pass1234")
        r = self.client.post(f"/api/incidents/{inc.pk}/action/",
                             {"type": "recu", "lieu": "Salle B"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.nb(self.admin), 1)
        # commentaire visible par Sup2 après escalade
        self.tester(avancer_minutes=65)
        self.client.post(f"/api/incidents/{inc.pk}/action/", {"type": "commentaire", "commentaire": "Clim en panne"},
                         content_type="application/json")
        self.client.login(username="sup2", password="pass1234")
        d = self.client.get(f"/api/incidents/{inc.pk}/").json()
        self.assertTrue(d["peut_agir"])
        self.assertTrue(any(a["commentaire"] == "Clim en panne" for a in d["actions"]))

    def test_login_requis_et_export(self):
        self.assertEqual(self.client.get("/").status_code, 302)
        self.assertEqual(self.client.get("/api/incidents/").status_code, 302)
        self.tester(scenario="froid")
        self.client.login(username="sup1", password="pass1234")
        r = self.client.get("/api/incidents/export/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r["Content-Type"])
        self.assertEqual(self.client.get("/api/incidents/calendrier/").status_code, 200)
        for page in ("/", "/historique/", "/incidents/", "/incidents/1/"):
            self.assertEqual(self.client.get(page).status_code, 200, page)
        self.assertEqual(self.client.get("/utilisateurs/").status_code, 403)


class UtilisateursTests(Base):
    def test_admin_gere_les_roles(self):
        self.client.login(username="sup1", password="pass1234")
        self.assertEqual(self.client.get("/api/utilisateurs/").status_code, 403)
        self.client.login(username="admin", password="pass1234")
        r = self.client.post("/api/utilisateurs/", {"username": "bob", "password": "abcd", "role": "sup2"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 201)
        bob = User.objects.get(username="bob")
        self.client.post(f"/api/utilisateurs/{bob.pk}/", {"role": "sup3"}, content_type="application/json")
        bob.refresh_from_db()
        self.assertEqual(bob.profil.role, "sup3")
        self.assertEqual(self.client.delete(f"/api/utilisateurs/{self.admin.pk}/").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/utilisateurs/{bob.pk}/").status_code, 200)
        for page in ("/utilisateurs/", "/testeur/"):
            self.assertEqual(self.client.get(page).status_code, 200, page)
