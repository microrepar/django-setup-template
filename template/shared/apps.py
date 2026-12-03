from django.apps import AppConfig


class SharedConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'shared'

    def ready(self):
        # Alerta de drift dos templates customizados do admin: roda no
        # startup de web, worker e testes — se a versão do Django mudou,
        # o aviso aparece nos logs logo na subida (ver shared.admin_templates).
        from .admin_templates import warn_if_django_version_changed

        warn_if_django_version_changed()
