from unittest import mock

from django.test import TestCase

from shared.admin_templates import (
    ADMIN_TEMPLATES_DJANGO_VERSION,
    warn_if_django_version_changed,
)


class AlertaDeDriftDeVersaoTestCase(TestCase):
    """Trocar a versão do Django tem que acender o alerta das cópias do admin.

    Os overrides em templates/admin/ são cópias congeladas de uma versão
    específica do framework: sem o alerta, uma atualização silenciosa deixa
    as páginas customizadas divergindo (markup/CSS/a11y do admin) sem que
    ninguém saiba que precisam ser regeneradas.
    """

    def test_django_diferente_do_registrado_emite_alerta(self):
        with (
            mock.patch('shared.admin_templates.django.get_version', return_value='9.9.9'),
            self.assertLogs('shared.admin_templates', level='WARNING') as logs,
        ):
            warn_if_django_version_changed()

        saida = ' '.join(logs.output)
        self.assertIn('9.9.9', saida)
        self.assertIn(ADMIN_TEMPLATES_DJANGO_VERSION, saida)
        self.assertIn('templates/admin', saida)

    def test_django_igual_ao_registrado_nao_emite_nada(self):
        with (
            mock.patch(
                'shared.admin_templates.django.get_version',
                return_value=ADMIN_TEMPLATES_DJANGO_VERSION,
            ),
            self.assertNoLogs('shared.admin_templates', level='WARNING'),
        ):
            warn_if_django_version_changed()
