"""Observabilidade do chokepoint de envio (LogEnvio + caixa de suporte).

Regras codificadas aqui:
1. Cada tentativa de envio grava UMA linha de LogEnvio com o desfecho
   (sucesso / falha transitória / falha permanente) e o erro mascarado.
2. A falha PERMANENTE (retries esgotados) dispara alerta IMEDIATO para
   SEND_SUPPORT_EMAIL_TO — o ponto cego de hoje: a falha só vira flag no
   usuário e ninguém vê.
3. O digest diário (beat 09:00) resume as últimas 24h; sem atividade,
   não envia (nada de spam diário na caixa do suporte).
4. PII: destinatários nunca entram em LogEnvio, alerta ou digest — a URL
   do Apps Script também nunca aparece inteira (mascarar_urls_appscript).
"""

from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from shared.models import LogEnvio
from shared.tasks import _enviar_alerta_falha, digest_diario_envios, send_email_task

SUPORTE = ['operacao@exemplo.gov.br']


@override_settings(SEND_SUPPORT_EMAIL_TO=SUPORTE)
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
                        'AKfycbx1234567890abcdefghijklmnopqrstu/exec'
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
        self.assertNotIn('AKfycbx1234567890abcdefghijklmnopqrstu', log.erro)
        self.assertIn('AKfycb…rstu', log.erro)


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
