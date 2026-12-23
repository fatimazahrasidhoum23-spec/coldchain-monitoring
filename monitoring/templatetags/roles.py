from django import template
from monitoring import incidents

register = template.Library()


@register.filter
def role_code(user):
    return incidents.role_de(user)


@register.filter
def role_nom(user):
    return incidents.NOMS_ROLES.get(incidents.role_de(user), "Sans rôle")
