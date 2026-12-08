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

from decouple import config as config_real
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


class TrustProxyExigeRedeDeProxiesTestCase(SimpleTestCase):
    """M3 do code review de novembro: com TRUST_PROXY=True o X-Forwarded-For
    é consultado, e a rede dos proxies imediatos não pode ficar opcional —
    sem ela, quem alcança o web SEM passar pelo nginx renova o header a
    cada tentativa e o lockout do axes nunca trava. Acesso DIRETO (ip:porta,
    sem proxy) usa TRUST_PROXY=False: o check é inerte, nada a configurar.

    A segunda metade do M3: sem proxy confiável, o header
    X-Forwarded-Proto: https forjado não pode convencer o Django de que a
    conexão é segura — SECURE_PROXY_SSL_HEADER só existe com TRUST_PROXY.
    """

    def _recarregar_com(self, env):
        import core.settings as modulo

        with mock.patch.dict(os.environ, env):
            importlib.reload(modulo)
            snapshot = {
                'TRUSTED_PROXY_NET': modulo.TRUSTED_PROXY_NET,
                'SECURE_PROXY_SSL_HEADER': modulo.SECURE_PROXY_SSL_HEADER,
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

    def test_trust_proxy_true_sem_net_adopta_o_default_docker(self):
        # ausente/sem preencher: o default cobre qualquer rede do Compose —
        # o operador de uma topologia Docker não configura nada
        import core.settings as modulo

        with mock.patch.dict(os.environ, {'TRUST_PROXY': 'True'}):
            os.environ.pop('TRUSTED_PROXY_NET', None)  # simula ausência
            importlib.reload(modulo)
            net = modulo.TRUSTED_PROXY_NET
        importlib.reload(modulo)

        self.assertEqual(net, '172.16.0.0/12')

    def test_trust_proxy_true_com_net_vazia_derruba_o_startup(self):
        # esvaziar à mão é configuração quebrada, não "modo sem validação"
        self._recarregar_e_derrubar(
            {'TRUST_PROXY': 'True', 'TRUSTED_PROXY_NET': ''}
        )

    def test_trust_proxy_true_com_cidr_invalido_derruba_o_startup(self):
        self._recarregar_e_derrubar(
            {'TRUST_PROXY': 'True', 'TRUSTED_PROXY_NET': '172.16'}
        )

    def test_sem_trust_proxy_o_header_de_proto_nao_e_honrado(self):
        snapshot = self._recarregar_com({'TRUST_PROXY': 'False'})

        self.assertIsNone(snapshot['SECURE_PROXY_SSL_HEADER'])

    def test_com_trust_proxy_o_header_de_proto_e_honrado(self):
        snapshot = self._recarregar_com({'TRUST_PROXY': 'True'})

        self.assertEqual(
            snapshot['SECURE_PROXY_SSL_HEADER'],
            ('HTTP_X_FORWARDED_PROTO', 'https'),
        )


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


class FilaDeTarefasObrigatoriaTestCase(SimpleTestCase):
    """A estrutura de envio é assíncrona SEMPRE (decisão 08/12/2026):
    CELERY_BROKER_URL vazia derruba o startup, no mesmo padrão de
    SECRET_KEY/AMBIENTE.

    O recuo síncrono (sem broker, disparo dentro da própria requisição)
    fazia o comportamento divergir entre ambientes: no modo com fila a
    falha de envio ficava no worker (com retentativas e alerta); no modo
    imediato estourava na requisição — a mesma action com resultado
    diferente por ambiente. Configuração ausente é erro de configuração.

    A suíte de testes continua executando as tarefas na hora (conftest,
    pytest_configure) — arranjo de teste para determinismo, não modo de
    operação: lá o broker é fictício e nada conecta a fila de verdade.
    """

    def _recarregar_e_derrubar(self, env):
        import core.settings as modulo

        with (
            mock.patch.dict(os.environ, env),
            self.assertRaises(ImproperlyConfigured),
        ):
            importlib.reload(modulo)
        importlib.reload(modulo)

    def _recarregar_com(self, env):
        import core.settings as modulo

        with mock.patch.dict(os.environ, env):
            importlib.reload(modulo)
            snapshot = {
                'CELERY_TASK_ALWAYS_EAGER': modulo.CELERY_TASK_ALWAYS_EAGER,
                'CELERY_TASK_EAGER_PROPAGATES': modulo.CELERY_TASK_EAGER_PROPAGATES,
            }
        importlib.reload(modulo)
        return snapshot

    def test_broker_vazio_derruba_o_startup(self):
        # sem fila configurada não existe "modo síncrono": é configuração
        # quebrada — startup morre com a mensagem de como corrigir
        self._recarregar_e_derrubar({'CELERY_BROKER_URL': ''})

    def test_broker_presente_sobe_e_operacao_e_assincrona(self):
        # com a fila no lugar, a operação é SEMPRE assíncrona: as flags
        # eager são constantes False, não derivadas da presença do broker —
        # este teste impede o retorno da fórmula `not CELERY_BROKER_URL`
        snapshot = self._recarregar_com(
            {'CELERY_BROKER_URL': 'redis://localhost:6379/0'}
        )

        self.assertIs(snapshot['CELERY_TASK_ALWAYS_EAGER'], False)
        self.assertIs(snapshot['CELERY_TASK_EAGER_PROPAGATES'], False)


class BancoObrigatorioSemFallbackSilenciosoTestCase(SimpleTestCase):
    """A DATABASE_URL é obrigatória (decisão 08/12/2026): definida em
    qualquer fonte (ambiente OU .env), é a única do banco; ausente em
    ambas, a subida morre — fail-fast no padrão de SECRET_KEY/
    CELERY_BROKER_URL. O fallback SQLite deixou de existir por completo:
    produção num arquivo local sem ninguém perceber é o desfecho errado.

    O comportamento antigo: o dj-database-url lia só o AMBIENTE, e o
    decouple lia o .env. Com a DATABASE_URL definida no .env mas ausente
    do ambiente (todo comando executado no host), o projeto caía no
    SQLite sem avisar — a suíte de testes inclusive rodava sobre um
    banco que não é o do projeto.
    """

    def _recarregar_com_database_url(self, valor):
        """Recarrega o settings com a DATABASE_URL simulando o papel do
        .env (o decouple lê o arquivo quando a variável não está no
        ambiente) e devolve a configuração de banco materializada."""
        import core.settings as modulo

        def config_com_database_url(chave, *args, **kwargs):
            if chave == 'DATABASE_URL':
                return valor
            return config_real(chave, *args, **kwargs)

        with (
            mock.patch.dict(os.environ),
            mock.patch('decouple.config', side_effect=config_com_database_url),
        ):
            # ausência do ambiente: só resta a fonte do .env (simulada)
            os.environ.pop('DATABASE_URL', None)
            importlib.reload(modulo)
            banco = dict(modulo.DATABASES['default'])
        importlib.reload(modulo)
        return banco

    def test_database_url_definida_e_a_unica_fonte_sem_export(self):
        # o cenário real de todo comando no host: variável definida no
        # .env, ausente do ambiente. Definida, o fallback deixa de
        # existir — o banco é o da URL, em qualquer contexto
        banco = self._recarregar_com_database_url(
            'postgres://postgres:senha@db:5432/postgres'
        )

        self.assertEqual(banco['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(banco['HOST'], 'db')
        self.assertEqual(banco['NAME'], 'postgres')

    def test_database_url_ausente_derruba_o_startup(self):
        # ausente do ambiente E do .env: configuração quebrada, não
        # "modo SQLite" — o banco é obrigatório, no mesmo padrão da
        # SECRET_KEY e da fila de tarefas
        with (
            mock.patch.dict(os.environ),
            self.assertRaises(ImproperlyConfigured),
        ):
            os.environ.pop('DATABASE_URL', None)
            import core.settings as modulo

            mock_decouple = mock.patch(
                'decouple.config',
                side_effect=lambda chave, *a, **kw: (
                    '' if chave == 'DATABASE_URL'
                    else config_real(chave, *a, **kw)
                ),
            )
            with mock_decouple:
                importlib.reload(modulo)
        importlib.reload(modulo)
