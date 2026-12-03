"""Checagem de cookies Secure armada só em AMBIENTE=PROD (decisão
26/11/2026): o fail-fast exigindo SESSION/CSRF_COOKIE_SECURE=True com
DEBUG=False vale exclusivamente para PROD. HOMOLOG/DEV rodam HTTP puro
sem bloqueio.

Os testes validam o settings vivo por reload: decouple lê os.environ com
prioridade sobre o .env, e o reload final restaura o módulo com o ambiente
real da suíte (mesmo padrão de test_send_email_task).
"""

import importlib
import os
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


class AmbienteProdExigeCookiesSecureTestCase(SimpleTestCase):
    def _recarregar_com(self, env):
        """Reexecuta core.settings com variáveis injetadas e devolve o
        snapshot dos valores materializados nessa execução.

        O reload não afeta django.conf.settings (já materializado): o
        isolamento é só do módulo, e o reload final restaura o estado com
        o ambiente real da suíte.
        """
        import core.settings as modulo

        with mock.patch.dict(os.environ, env):
            importlib.reload(modulo)
            snapshot = {
                'AMBIENTE': modulo.AMBIENTE,
                'SESSION_COOKIE_SECURE': modulo.SESSION_COOKIE_SECURE,
                'CSRF_COOKIE_SECURE': modulo.CSRF_COOKIE_SECURE,
            }
        importlib.reload(modulo)
        return snapshot

    def _recarregar_e_derrubar(self, env):
        import core.settings as modulo

        with (
            mock.patch.dict(os.environ, env),
            self.assertRaises(ImproperlyConfigured),
        ):
            importlib.reload(modulo)
        importlib.reload(modulo)

    def test_prod_debug_false_cookies_inseguros_derruba_o_startup(self):
        self._recarregar_e_derrubar({
            'DEBUG': 'False',
            'AMBIENTE': 'PROD',
            'SESSION_COOKIE_SECURE': 'False',
            'CSRF_COOKIE_SECURE': 'False',
        })

    def test_prod_com_cookies_secure_sobe(self):
        snapshot = self._recarregar_com({
            'DEBUG': 'False',
            'AMBIENTE': 'PROD',
            'SESSION_COOKIE_SECURE': 'True',
            'CSRF_COOKIE_SECURE': 'True',
        })
        self.assertIs(snapshot['SESSION_COOKIE_SECURE'], True)
        self.assertIs(snapshot['CSRF_COOKIE_SECURE'], True)

    def test_prod_minusculo_normaliza_e_arma_a_checagem(self):
        # "prod" que virasse ambiente desconhecido desarmaria a checagem de
        # produção em silêncio — o pior desfecho que a flag existe para
        # impedir.
        snapshot = self._recarregar_com({
            'DEBUG': 'False',
            'AMBIENTE': ' prod ',
            'SESSION_COOKIE_SECURE': 'True',
            'CSRF_COOKIE_SECURE': 'True',
        })
        self.assertEqual(snapshot['AMBIENTE'], 'PROD')

    def test_homolog_debug_false_cookies_inseguros_sobe(self):
        snapshot = self._recarregar_com({
            'DEBUG': 'False',
            'AMBIENTE': 'HOMOLOG',
            'SESSION_COOKIE_SECURE': 'False',
            'CSRF_COOKIE_SECURE': 'False',
        })
        self.assertEqual(snapshot['AMBIENTE'], 'HOMOLOG')

    def test_ambiente_ausente_vale_dev(self):
        snapshot = self._recarregar_com({
            'DEBUG': 'False',
            'SESSION_COOKIE_SECURE': 'False',
            'CSRF_COOKIE_SECURE': 'False',
        })
        self.assertEqual(snapshot['AMBIENTE'], 'DEV')

    def test_ambiente_vazia_vale_dev(self):
        snapshot = self._recarregar_com({
            'DEBUG': 'False',
            'AMBIENTE': '   ',
            'SESSION_COOKIE_SECURE': 'False',
            'CSRF_COOKIE_SECURE': 'False',
        })
        self.assertEqual(snapshot['AMBIENTE'], 'DEV')

    def test_ambiente_invalida_derruba_o_startup(self):
        # Presente e fora da lista = configuração quebrada, não "modo sem
        # checagem" em silêncio (mesmo racional de SEND_TEST_EMAIL_TO).
        self._recarregar_e_derrubar({'AMBIENTE': 'PRODUCAO'})
