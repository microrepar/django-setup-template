import importlib
import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings

from shared.email_texto import com_rodape_automatico
from shared.tasks import redirecionar_para_teste, send_email_task

User = get_user_model()


class ActivationEmailFailureRecordTestCase(TestCase):
    """O registro de falha acende só quando os retries esgotam.

    Entre o gate de cota do formulário e este task, outra requisição pode
    consumir a última cota da fila: o usuário viu "enviamos", o link
    nunca chega. Sem a flag no usuário, a conta órfã só existiria no log
    do worker. Marcar durante o backoff seria registro piscando no admin
    — a falha ainda pode se resolver sozinha.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            'sem-link@exemplo.com',
            'senha-forte-123',
            first_name='Sem',
            last_name='Link',
        )

    def test_sucesso_apaga_o_registro_de_falha(self):
        User.objects.filter(pk=self.user.pk).update(activation_email_failed=True)

        with mock.patch('shared.tasks.EmailMultiAlternatives'):
            send_email_task.run('assunto', 'corpo', [self.user.email], user_id=self.user.pk)

        self.user.refresh_from_db()
        self.assertFalse(self.user.activation_email_failed)

    def test_falha_na_ultima_tentativa_acende_o_registro(self):
        send_email_task.push_request(retries=send_email_task.max_retries)
        try:
            with (
                mock.patch('shared.tasks.EmailMultiAlternatives', side_effect=RuntimeError('cota esgotada')),
                self.assertRaises(RuntimeError),
            ):
                send_email_task.run('assunto', 'corpo', [self.user.email], user_id=self.user.pk)
        finally:
            send_email_task.pop_request()

        self.user.refresh_from_db()
        self.assertTrue(self.user.activation_email_failed)

    def test_falha_com_retentativas_restantes_nao_acende(self):
        send_email_task.push_request(retries=0)
        try:
            with (
                mock.patch('shared.tasks.EmailMultiAlternatives', side_effect=OSError('google lento')),
                self.assertRaises(OSError),
            ):
                send_email_task.run('assunto', 'corpo', [self.user.email], user_id=self.user.pk)
        finally:
            send_email_task.pop_request()

        self.user.refresh_from_db()
        self.assertFalse(self.user.activation_email_failed)

    def test_reset_sem_user_id_falha_sem_registrar_usuario(self):
        # o reset não registra: sem model de solicitação, a falha segue
        # só no log do worker
        send_email_task.push_request(retries=send_email_task.max_retries)
        try:
            with (
                mock.patch('shared.tasks.EmailMultiAlternatives', side_effect=RuntimeError('x')),
                self.assertRaises(RuntimeError),
            ):
                send_email_task.run('assunto', 'corpo', ['alguem@exemplo.com'])
        finally:
            send_email_task.pop_request()

        self.assertFalse(User.objects.filter(activation_email_failed=True).exists())


class EmailSendTestToDesligadoTestCase(TestCase):
    """Sem SEND_TEST_EMAIL_TO, nada muda: destinatário, assunto e log
    seguem exatamente como antes da flag existir.

    A inércia é a segurança do default: nenhum projeto gerado muda de
    comportamento ao atualizar o template — e este teste falha se alguém
    tornar o redirecionamento incondicional.
    """

    def test_destinatario_assunto_e_log_intactos(self):
        with self.assertNoLogs('shared.tasks', level='WARNING'):
            send_email_task.run('assunto', 'corpo', ['joao@exemplo.com'])

        self.assertEqual(len(mail.outbox), 1)
        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.to, ['joao@exemplo.com'])
        self.assertEqual(mensagem.subject, 'assunto')
        self.assertIsNone(mensagem.message().get('X-Original-To'))


@override_settings(SEND_TEST_EMAIL_TO='homolog@exemplo.test')
class EmailSendTestToLigadoTestCase(TestCase):
    """Com SEND_TEST_EMAIL_TO definida, o disparo chega só à caixa de
    teste — pelo backend configurado, que continua enviando de verdade:
    é o caminho real (retries, quota, flags de falha) que se homologa.

    O destinatário real precisa seguir legível (assunto + X-Original-To):
    é o rastro de quem receberia a mensagem se o modo estivesse desligado.
    """

    def test_redireciona_para_a_caixa_de_teste(self):
        send_email_task.run('assunto', 'corpo', ['joao@exemplo.com'])

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['homolog@exemplo.test'])

    def test_assunto_e_header_preservam_o_destinatario_real(self):
        send_email_task.run('Bem-vindo!', 'corpo', ['joao@exemplo.com'])

        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.subject, '[TESTE → joao@exemplo.com] Bem-vindo!')
        self.assertEqual(mensagem.message().get('X-Original-To'), 'joao@exemplo.com')

    def test_multiplos_destinatarios_sao_substituidos_e_listados(self):
        send_email_task.run(
            'assunto', 'corpo', ['joao@exemplo.com', 'maria@exemplo.com']
        )

        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.to, ['homolog@exemplo.test'])
        self.assertEqual(
            mensagem.subject,
            '[TESTE → joao@exemplo.com, maria@exemplo.com] assunto',
        )
        self.assertEqual(
            mensagem.message().get('X-Original-To'),
            'joao@exemplo.com, maria@exemplo.com',
        )

    def test_aviso_de_redirecionamento_no_log(self):
        # O modo nunca pode passar despercebido no log do worker/container.
        with self.assertLogs('shared.tasks', level='WARNING') as contexto:
            send_email_task.run('assunto', 'corpo', ['joao@exemplo.com'])

        self.assertIn('joao@exemplo.com', contexto.output[0])
        self.assertIn('homolog@exemplo.test', contexto.output[0])


class EmailSendTestToInvalidaTestCase(TestCase):
    """Endereço de teste malformado derruba o startup (fail-fast), no
    mesmo padrão das validações SECURE_*.

    Valor quebrado não pode virar "modo desligado" em silêncio: o
    operador acharia que homologa com redirecionamento e o disparo
    seguiria para o destinatário real — o pior desfecho que a flag
    existe para impedir.
    """

    def test_valor_sem_arroba_derruba_o_startup(self):
        self._recarregar_com('sem-arroba')

    def test_valor_so_com_espacos_derruba_o_startup(self):
        # presente, mas vazio após strip: lixo de configuração, não "off"
        self._recarregar_com('   ')

    def _recarregar_com(self, valor):
        """Reexecuta core.settings com a variável injetada no ambiente.

        O reload não afeta django.conf.settings (já materializado): o
        isolamento é só do módulo, e o reload final restaura o estado
        com o ambiente real da suíte.
        """
        import core.settings as modulo

        with (
            mock.patch.dict(os.environ, {'SEND_TEST_EMAIL_TO': valor}),
            self.assertRaises(ImproperlyConfigured),
        ):
            importlib.reload(modulo)
        importlib.reload(modulo)


class EmailAutomaticoMultipartTestCase(TestCase):
    """Todo disparo sai multipart/alternative: parte text/plain gerada do
    HTML com rodapé de automação e cabeçalhos anti-auto-resposta.

    O backend SMTP envia o corpo verbatim como text/plain — sem a
    alternativa HTML, o cliente do destinatário mostra o fonte cru; sem
    o texto gerado, clientes sem HTML perdem o conteúdo.
    """

    HTML = '<p>Olá!</p><p><a href="http://x.test/pesquisa/1/">Responder</a></p>'

    def test_corpo_texto_com_rodape_e_alternativa_html(self):
        # Expectativa literal, sem chamar html_para_texto: o oráculo do
        # corpo não pode depender da função sob teste.
        texto_esperado = (
            'Olá!\n'
            'Responder (http://x.test/pesquisa/1/)\n'
            'Este é um e-mail enviado automaticamente. Por favor, não responda.'
        )
        send_email_task.run('assunto', self.HTML, ['joao@exemplo.com'])

        mensagem = mail.outbox[0]
        html_esperado = com_rodape_automatico(self.HTML)
        self.assertEqual(mensagem.body, texto_esperado)
        self.assertEqual(mensagem.alternatives, [(html_esperado, 'text/html')])

    def test_estrutura_mime_e_multipart_alternative(self):
        send_email_task.run('assunto', self.HTML, ['joao@exemplo.com'])

        self.assertEqual(
            mail.outbox[0].message().get_content_type(), 'multipart/alternative'
        )

    def test_cabecalhos_de_automacao_presentes(self):
        send_email_task.run('assunto', self.HTML, ['joao@exemplo.com'])

        mensagem = mail.outbox[0].message()
        self.assertEqual(mensagem.get('Auto-Submitted'), 'auto-generated')
        self.assertIn('AutoReply', mensagem.get('X-Auto-Response-Suppress', ''))

    @override_settings(SEND_TEST_EMAIL_TO='homolog@exemplo.test')
    def test_cabecalhos_de_automacao_coexistem_com_o_redirect(self):
        send_email_task.run('assunto', self.HTML, ['joao@exemplo.com'])

        mensagem = mail.outbox[0].message()
        self.assertEqual(mensagem.get('X-Original-To'), 'joao@exemplo.com')
        self.assertEqual(mensagem.get('Auto-Submitted'), 'auto-generated')


@override_settings(SEND_TEST_EMAIL_TO='homolog@exemplo.test')
class RedirecionarComRotuloTestCase(TestCase):
    """``rotulo`` substitui o destinatário no assunto e no log: um
    identificador não sensível evita que o endereço do destinatário vá
    para texto armazenado fora do sistema (assunto da caixa de teste, log
    do worker). O destinatário real segue só no X-Original-To — dentro
    da mensagem que já saiu. Sem rotulo, o comportamento original
    (destinatários no assunto) se mantém."""

    def test_rotulo_substitui_o_destinatario_no_assunto(self):
        with self.assertLogs('shared.tasks', level='WARNING') as contexto:
            subject, to, headers = redirecionar_para_teste(
                'assunto', ['joao@exemplo.com'], rotulo='PROTOCOLO-2026-1'
            )

        self.assertEqual(subject, '[TESTE → PROTOCOLO-2026-1] assunto')
        self.assertEqual(to, ['homolog@exemplo.test'])
        self.assertNotIn('joao@exemplo.com', subject)
        self.assertNotIn('joao@exemplo.com', contexto.output[0])
        self.assertEqual(headers, {'X-Original-To': 'joao@exemplo.com'})

    def test_sem_rotulo_mantem_os_destinatarios_no_assunto(self):
        subject, to, headers = redirecionar_para_teste(
            'assunto', ['joao@exemplo.com']
        )

        self.assertEqual(subject, '[TESTE → joao@exemplo.com] assunto')
        self.assertEqual(to, ['homolog@exemplo.test'])
        self.assertEqual(headers, {'X-Original-To': 'joao@exemplo.com'})
