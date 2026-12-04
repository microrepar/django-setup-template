"""Observabilidade do chokepoint de envio (LogEnvio + caixa de suporte).

Regras codificadas aqui:
1. Cada tentativa de envio grava UMA linha de LogEnvio com o desfecho
   (sucesso / falha transitória / falha permanente) e o erro mascarado.
2. A falha PERMANENTE (retries esgotados) dispara alerta IMEDIATO para
   SEND_SUPPORT_EMAIL_TO — o ponto cego de hoje: a falha só vira flag no
   usuário e ninguém vê.
3. O digest diário (beat 08:00) resume as últimas 24h; sem atividade,
   não envia (nada de spam diário na caixa do suporte) — e 'enviado'
   também é False quando não há caixa de suporte configurada.
4. PII: destinatários nunca entram em LogEnvio, alerta ou digest — a URL
   do Apps Script também nunca aparece inteira (mascarar_urls_appscript).
5. Alerta e digest não furam a homologação: o redirect de
   SEND_TEST_EMAIL_TO vale para eles, e o HTML de ambos escapa os campos
   do log (o texto do erro vem do servidor de e-mail, não é HTML nosso).
6. Log é auditoria: o admin de LogEnvio não cria, não edita e não apaga.
"""

from datetime import timedelta
from smtplib import SMTPRecipientsRefused
from unittest import mock

from django.contrib import admin as dj_admin
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from shared.models import LogEnvio
from shared.tasks import _enviar_alerta_falha, digest_diario_envios, send_email_task

SUPORTE = ['operacao@exemplo.gov.br']
User = get_user_model()


@override_settings(SEND_SUPPORT_EMAIL_TO=SUPORTE, SEND_TEST_EMAIL_TO='')
class LogNoGargaloTestCase(TestCase):
    """O send_email_task grava LogEnvio em cada desfecho."""

    def test_sucesso_grava_log_sem_alerta(self):
        send_email_task.run('assunto', '<p>corpo</p>', ['joao@exemplo.com'], tipo='ativacao')

        log = LogEnvio.objects.get()
        self.assertEqual(log.status, LogEnvio.Status.SUCESSO)
        self.assertEqual(log.tipo, 'ativacao')
        self.assertEqual(log.erro, '')
        # só o e-mail do disparo em si; sucesso não alerta o suporte
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['joao@exemplo.com'])

    def test_falha_transitoria_grava_log_sem_alerta(self):
        send_email_task.push_request(retries=0)
        try:
            with (
                mock.patch(
                    'shared.tasks.EmailMultiAlternatives', side_effect=OSError('google lento')
                ),
                self.assertRaises(OSError),
            ):
                send_email_task.run('assunto', 'corpo', ['joao@exemplo.com'], tipo='reset')
        finally:
            send_email_task.pop_request()

        log = LogEnvio.objects.get()
        self.assertEqual(log.status, LogEnvio.Status.FALHA_TRANSITORIA)
        self.assertEqual(log.tipo, 'reset')
        self.assertEqual(len(mail.outbox), 0)

    def test_falha_permanente_grava_log_e_dispara_alerta(self):
        # retries esgotados: desfecho definitivo — grava PERMANENTE e chama
        # o alerta imediato (o envio real do alerta é testado à parte)
        send_email_task.push_request(retries=send_email_task.max_retries)
        try:
            with (
                mock.patch(
                    'shared.tasks.EmailMultiAlternatives',
                    side_effect=RuntimeError('cota esgotada'),
                ),
                mock.patch('shared.tasks._enviar_alerta_falha') as alerta,
                self.assertRaises(RuntimeError),
            ):
                send_email_task.run('assunto', 'corpo', ['joao@exemplo.com'], tipo='ativacao')
        finally:
            send_email_task.pop_request()

        log = LogEnvio.objects.get()
        self.assertEqual(log.status, LogEnvio.Status.FALHA_PERMANENTE)
        self.assertEqual(log.tipo, 'ativacao')
        self.assertEqual(log.erro, 'cota esgotada')
        alerta.assert_called_once_with(log)

    def test_erro_gravado_nunca_carrega_destinatario_nem_url_inteira(self):
        # o destinatário é PII e a URL do Apps Script é credencial: o funil
        # único mascara antes de gravar
        send_email_task.push_request(retries=send_email_task.max_retries)
        try:
            with (
                mock.patch(
                    'shared.tasks.EmailMultiAlternatives',
                    side_effect=RuntimeError(
                        'recusado em https://script.google.com/macros/s/'
                        'AKfycbx1234567890abcdefghijklmnopqrstu/exec '
                        'para joao@exemplo.com'
                    ),
                ),
                mock.patch('shared.tasks._enviar_alerta_falha'),
                self.assertRaises(RuntimeError),
            ):
                send_email_task.run('assunto', 'corpo', ['joao@exemplo.com'], tipo='ativacao')
        finally:
            send_email_task.pop_request()

        log = LogEnvio.objects.get()
        self.assertNotIn('joao@exemplo.com', log.erro)
        self.assertIn('jo***@exemplo.com', log.erro)
        self.assertNotIn('AKfycbx1234567890abcdefghijklmnopqrstu', log.erro)
        self.assertIn('AKfycb…rstu', log.erro)

    def test_erro_smtp_recusado_mascara_destinatario(self):
        # vetor real de PII: SMTPRecipientsRefused (OSError, cai no mesmo
        # except) carrega o destinatário recusado no próprio texto
        send_email_task.push_request(retries=send_email_task.max_retries)
        recusa = SMTPRecipientsRefused({'joao@exemplo.com': (550, b'user unknown')})
        try:
            with (
                mock.patch('shared.tasks.EmailMultiAlternatives', side_effect=recusa),
                mock.patch('shared.tasks._enviar_alerta_falha'),
                self.assertRaises(SMTPRecipientsRefused),
            ):
                send_email_task.run('assunto', 'corpo', ['joao@exemplo.com'], tipo='ativacao')
        finally:
            send_email_task.pop_request()

        log = LogEnvio.objects.get()
        self.assertNotIn('joao@exemplo.com', log.erro)
        self.assertIn('jo***@exemplo.com', log.erro)


@override_settings(SEND_TEST_EMAIL_TO='')
class AlertaDeFalhaTestCase(TestCase):
    """O alerta imediato sai para a caixa de suporte, sem PII."""

    def _log(self, tipo='ativacao', erro='cota esgotada'):
        return LogEnvio.objects.create(
            tipo=tipo,
            status=LogEnvio.Status.FALHA_PERMANENTE,
            erro=erro,
        )

    @override_settings(SEND_SUPPORT_EMAIL_TO=SUPORTE)
    def test_alerta_vai_para_o_suporte_com_contexto_e_sem_pii(self):
        _enviar_alerta_falha(self._log())

        self.assertEqual(len(mail.outbox), 1)
        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.to, SUPORTE)
        self.assertIn('FALHA', mensagem.subject)
        self.assertIn('ativacao', mensagem.body)
        self.assertIn('cota esgotada', mensagem.body)
        self.assertNotIn('joao@', mensagem.body)
        self.assertNotIn('joao@', mensagem.subject)

    @override_settings(SEND_SUPPORT_EMAIL_TO=[])
    def test_sem_destino_de_suporte_nao_envia_e_avisa_no_log(self):
        with self.assertLogs('shared.tasks', level='WARNING'):
            _enviar_alerta_falha(self._log())

        self.assertEqual(len(mail.outbox), 0)

    @override_settings(SEND_SUPPORT_EMAIL_TO=SUPORTE)
    def test_alerta_escapa_o_html_do_erro(self):
        # o texto do erro vem do servidor SMTP/Apps Script, não é HTML
        # nosso: sem escape vira injeção na caixa do suporte
        _enviar_alerta_falha(self._log(erro='<script>alert("x")</script> <b>'))

        html = mail.outbox[0].alternatives[0][0]
        self.assertNotIn('<script>', html)
        self.assertNotIn('<b>', html)
        self.assertIn('&lt;script&gt;alert(', html)
        self.assertIn('&lt;b&gt;', html)

    @override_settings(
        SEND_SUPPORT_EMAIL_TO=SUPORTE,
        SEND_TEST_EMAIL_TO='qa@exemplo.gov.br',
    )
    def test_alerta_respeita_redirect_de_homologacao(self):
        # homologação não pode furar a observabilidade: o alerta segue
        # para a caixa de teste, com o suporte real no X-Original-To
        _enviar_alerta_falha(self._log())

        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.to, ['qa@exemplo.gov.br'])
        self.assertIn('[TESTE →', mensagem.subject)
        self.assertEqual(
            mensagem.extra_headers.get('X-Original-To'),
            'operacao@exemplo.gov.br',
        )


@override_settings(SEND_SUPPORT_EMAIL_TO=SUPORTE, SEND_TEST_EMAIL_TO='')
class DigestDiarioTestCase(TestCase):
    """O digest resume as últimas 24h — e só dispara com atividade."""

    def _semear(self, horas_atras, tipo, status, erro=''):
        log = LogEnvio.objects.create(tipo=tipo, status=status, erro=erro)
        LogEnvio.objects.filter(pk=log.pk).update(
            created_at=timezone.now() - timedelta(hours=horas_atras)
        )

    def test_resumo_cobre_apenas_as_ultimas_24h(self):
        self._semear(2, 'ativacao', LogEnvio.Status.SUCESSO)
        self._semear(5, 'reset', LogEnvio.Status.FALHA_PERMANENTE, erro='timeout')
        self._semear(25, 'ativacao', LogEnvio.Status.SUCESSO)  # fora da janela

        resultado = digest_diario_envios.run()

        self.assertIs(resultado['enviado'], True)
        self.assertEqual(resultado['total'], 2)
        self.assertEqual(resultado['sucessos'], 1)
        self.assertEqual(resultado['permanentes'], 1)
        self.assertEqual(len(mail.outbox), 1)
        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.to, SUPORTE)
        self.assertIn('Digest', mensagem.subject)
        self.assertIn('timeout', mensagem.body)
        self.assertNotIn('joao@', mensagem.body)

    def test_sem_atividade_na_janela_nao_envia(self):
        self._semear(30, 'ativacao', LogEnvio.Status.SUCESSO)

        resultado = digest_diario_envios.run()

        self.assertIs(resultado['enviado'], False)
        self.assertEqual(len(mail.outbox), 0)

    def test_digest_nao_gera_log_de_envio(self):
        # o próprio digest passa FORA do chokepoint: se ele gravasse
        # LogEnvio, a próxima edição do resumo contaria o resumo anterior
        self._semear(1, 'ativacao', LogEnvio.Status.SUCESSO)
        antes = LogEnvio.objects.count()

        digest_diario_envios.run()

        self.assertEqual(LogEnvio.objects.count(), antes)

    def test_digest_escapa_o_html_do_erro(self):
        # o erro vem do servidor de e-mail, não é HTML nosso: o digest
        # precisa escapar antes de montar o corpo
        self._semear(
            2, 'reset', LogEnvio.Status.FALHA_PERMANENTE,
            erro='<script>alert("x")</script>',
        )

        digest_diario_envios.run()

        html = mail.outbox[0].alternatives[0][0]
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;alert(', html)

    @override_settings(SEND_TEST_EMAIL_TO='qa@exemplo.gov.br')
    def test_digest_respeita_redirect_de_homologacao(self):
        self._semear(2, 'ativacao', LogEnvio.Status.SUCESSO)

        digest_diario_envios.run()

        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.to, ['qa@exemplo.gov.br'])
        self.assertIn('[TESTE →', mensagem.subject)

    @override_settings(SEND_SUPPORT_EMAIL_TO=[])
    def test_digest_sem_destino_de_suporte_reporta_nao_enviado(self):
        # 'enviado' não pode mentir: sem SEND_SUPPORT_EMAIL_TO o digest
        # não sai — mesmo com atividade na janela
        self._semear(2, 'ativacao', LogEnvio.Status.SUCESSO)

        with self.assertLogs('shared.tasks', level='WARNING'):
            resultado = digest_diario_envios.run()

        self.assertIs(resultado['enviado'], False)
        self.assertEqual(len(mail.outbox), 0)


class LogEnvioAdminTestCase(TestCase):
    """Log é auditoria: o admin de LogEnvio é somente leitura completo."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_user(
            'super@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )

    def test_admin_do_log_nao_permite_add_change_nem_delete(self):
        admin_do_log = dj_admin.site._registry[LogEnvio]
        requisicao = RequestFactory().get('/')
        # superusuário no request: o default do Django liberaria tudo —
        # é exatamente isso que a proibição explícita precisa negar
        requisicao.user = self.superuser

        self.assertIs(admin_do_log.has_add_permission(requisicao), False)
        self.assertIs(admin_do_log.has_change_permission(requisicao, None), False)
        self.assertIs(admin_do_log.has_delete_permission(requisicao, None), False)
