"""Drift dos overrides do admin (templates/admin/) contra a versão do Django.

Os overrides do admin (login.html, index.html, nav_sidebar.html) são cópias
congeladas dos templates do Django da versão em que foram gerados: ao subir
o framework, elas não acompanham e precisam ser regeneradas à mão (cada cópia
documenta a adaptação no próprio topo). Este módulo guarda a versão contra a
qual as cópias foram regeneradas e alerta no startup quando a versão em
execução deixa de ser essa — o sinal para reabrir as cópias e comparar.
"""
import logging

import django

logger = logging.getLogger(__name__)

# Versão do Django contra a qual as cópias em templates/admin/ foram
# regeneradas pela última vez. Ao regenerar, atualizar esta constante no
# mesmo commit das cópias.
ADMIN_TEMPLATES_DJANGO_VERSION = '5.2.18'


def warn_if_django_version_changed() -> None:
    atual = django.get_version()
    if atual != ADMIN_TEMPLATES_DJANGO_VERSION:
        logger.warning(
            'Django %s em execução, mas os overrides do admin em templates/'
            'admin/ foram regenerados para %s: compare as cópias (login.html, '
            'index.html, nav_sidebar.html) com os originais em '
            'django/contrib/admin/templates/admin/ e, ao regenerar, atualize '
            'ADMIN_TEMPLATES_DJANGO_VERSION em shared/admin_templates.py.',
            atual,
            ADMIN_TEMPLATES_DJANGO_VERSION,
        )
