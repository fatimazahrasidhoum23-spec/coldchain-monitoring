from rest_framework import serializers
from .models import Mesure


class MesureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Mesure
        fields = ["id", "capteur_id", "temperature", "humidite", "date_mesure", "statut"]
        read_only_fields = ["id", "date_mesure", "statut"]
