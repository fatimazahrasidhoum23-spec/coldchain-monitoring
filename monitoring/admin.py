from django.contrib import admin
from .models import Mesure, Parametre


@admin.register(Mesure)
class MesureAdmin(admin.ModelAdmin):
    list_display = ("id", "capteur_id", "temperature", "humidite", "date_mesure")
    list_filter = ("capteur_id", "date_mesure")
    date_hierarchy = "date_mesure"


@admin.register(Parametre)
class ParametreAdmin(admin.ModelAdmin):
    list_display = ("temp_min", "temp_max", "intervalle_secondes")

    def has_add_permission(self, request):
        return not Parametre.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


from .models import Action, Incident, Notification, Profil  # noqa: E402

admin.site.register(Profil)
admin.site.register(Incident)
admin.site.register(Action)
admin.site.register(Notification)
