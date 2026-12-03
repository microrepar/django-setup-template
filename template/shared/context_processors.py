from django.conf import settings


def site_name(request):
    """Expõe a marca (SITE_NAME) e o modo DEBUG aos templates.

    O admin injeta site_title/site_header só nas views dele (each_context);
    nas views do app que estendem os templates do admin (signup, reset de
    senha), este processor cobre o vácuo — sem ele, os defaults i18n do
    template ("Administração do Django") reaparecem. O debug habilita o
    acesso a páginas de desenvolvimento (ex.: link do signup no login)."""
    return {
        'site_name': settings.SITE_NAME,
        'site_title': settings.SITE_NAME,
        'site_header': settings.SITE_NAME,
        'debug': settings.DEBUG,
    }
