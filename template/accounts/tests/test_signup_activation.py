import re
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts.tokens import activation_token_generator

User = get_user_model()

SIGNUP_DATA = {
    'email': 'novo@exemplo.com',
    'first_name': 'Nova',
    'last_name': 'Pessoa',
    'password1': 'senha-forte-789',
    'password2': 'senha-forte-789',
}


@override_settings(DEBUG=True)
class SignupActivationFlowTestCase(TestCase):
    """O cadastro só se completa com a posse do e-mail comprovada pelo link.

    Sem essa checagem, qualquer pessoa cria conta com o e-mail de outra e
    fica logada nela — o e-mail de ativação é a prova de posse. O signup só
    existe com DEBUG (desenvolvimento): em produção não há cadastro público.
    """

    def test_signup_nao_loga_e_envia_email_de_ativacao(self):
        response = self.client.post(reverse('signup'), SIGNUP_DATA)

        self.assertRedirects(response, reverse('activation_sent'))
        user = User.objects.get(email='novo@exemplo.com')
        self.assertFalse(user.email_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['novo@exemplo.com'])
        self.assertIn('Confirme', mail.outbox[0].subject)

    @mock.patch('accounts.views.send_email_task')
    def test_activation_email_e_enfileirado_no_celery(self, task):
        # o POST do cadastro não pode segurar a requisição esperando o
        # Google: o envio vai para a fila do Celery
        self.client.post(reverse('signup'), SIGNUP_DATA)

        task.delay.assert_called_once()
        subject, _body, to = task.delay.call_args[0]
        self.assertEqual(to, ['novo@exemplo.com'])
        self.assertIn('Confirme', subject)

    @mock.patch('accounts.forms.quota_chain_available', return_value=False)
    @mock.patch('accounts.views.send_email_task')
    def test_signup_recusado_quando_a_fila_de_envio_esgota(self, task, _gate):
        # sem cota na fila, a conta nem nasce: cadastro sem e-mail de
        # ativação é conta morta — e o usuário fica sabendo que o limite
        # é do sistema, não dele
        response = self.client.post(reverse('signup'), SIGNUP_DATA)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'capacidade diária de cadastros')
        self.assertEqual(User.objects.count(), 0)
        task.delay.assert_not_called()

    def test_link_de_ativacao_confirma_o_email(self):
        self.client.post(reverse('signup'), SIGNUP_DATA)
        match = re.search(r'/accounts/activate/[^/]+/[^/\s]+/', mail.outbox[0].body)
        self.assertIsNotNone(match, 'o e-mail de ativação deve conter o link com uid e token')

        response = self.client.get(match.group(0))

        self.assertTrue(response.context['validlink'])
        user = User.objects.get(email='novo@exemplo.com')
        self.assertTrue(user.email_verified)

    def test_link_de_ativacao_e_de_uso_unico(self):
        # um link de ativação vale exatamente uma confirmação: a verificação
        # incrementa o nonce, que entra no hash — o link usado morre
        self.client.post(reverse('signup'), SIGNUP_DATA)
        match = re.search(r'/accounts/activate/[^/]+/[^/\s]+/', mail.outbox[0].body)

        primeira = self.client.get(match.group(0))
        self.assertTrue(primeira.context['validlink'])

        segunda = self.client.get(match.group(0))
        self.assertFalse(segunda.context['validlink'])

    def test_signup_traz_a_marca(self):
        # fora das views do admin, site_title/site_header vêm do context
        # processor — sem ele, o título do template default do admin seria
        # "Administração do Django"
        response = self.client.get(reverse('signup'))

        self.assertContains(response, settings.SITE_NAME)
        self.assertNotContains(response, 'Administração do Django')

    def test_signup_responde_404_fora_de_debug(self):
        # em produção não há cadastro público: o acesso de usuário é
        # exclusivamente pelo admin, com contas criadas por administrador
        with override_settings(DEBUG=False):
            response = self.client.get(reverse('signup'))

        self.assertEqual(response.status_code, 404)
        self.assertEqual(User.objects.count(), 0)

    def test_token_novo_sobrevive_ao_login_e_o_usado_morre(self):
        # o login muda o last_login; o token de ativação não pode embutir
        # esse valor (o gerador padrão o embutiria e o link morreria no
        # primeiro login)
        self.client.post(reverse('signup'), SIGNUP_DATA)
        match = re.search(r'/accounts/activate/[^/]+/[^/\s]+/', mail.outbox[0].body)
        self.client.get(match.group(0))  # ativa
        # sessão real pós-ativação: a conta recém-ativada autentica
        # (force_login: o alvo é o token, não a autenticação — e o login
        # via client.login não trafega request, que o axes exige)
        user = User.objects.get(email='novo@exemplo.com')
        self.client.force_login(user)
        self.assertIn('_auth_user_id', self.client.session)

        # token NOVO segue válido depois do login; o link usado, não
        token_fresco = activation_token_generator.make_token(user)
        self.assertTrue(activation_token_generator.check_token(user, token_fresco))
        response = self.client.get(match.group(0))
        self.assertFalse(response.context['validlink'])

    def test_token_invalido_nao_confirma_o_email(self):
        user = User.objects.create_user('vitima@exemplo.com', 'senha-forte-123')
        uid = urlsafe_base64_encode(force_bytes(user.pk))

        response = self.client.get(f'/accounts/activate/{uid}/token-invalido/')

        self.assertFalse(response.context['validlink'])
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    def test_verificacoes_concorrentes_nao_perdem_o_incremento_do_nonce(self):
        # dois cliques no mesmo link que leem o mesmo estado antes de
        # qualquer save não podem perder a atualização (lost update):
        # cada verificação grava +1 sobre a coluna no banco, não um valor
        # calculado sobre uma leitura que pode estar velha. O desfecho da
        # corrida é inofensivo (verificar duas vezes é idempotente), mas
        # com o incremento perdido um token NOVO nasceria com nonce velho.
        user = User.objects.create_user('corrida@exemplo.com', 'senha-forte-123')

        # duas "requisições" que leram o nonce=0 antes de qualquer save
        requisicao_a = User.objects.get(pk=user.pk)
        requisicao_b = User.objects.get(pk=user.pk)

        requisicao_a.ativar_email()
        requisicao_b.ativar_email()

        user.refresh_from_db()
        self.assertEqual(user.activation_nonce, 2)
