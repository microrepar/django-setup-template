"""A linha do log de envio identifica QUAL disparo foi (decisão 08/12/2026).

A falha que originou isto era real: o log dizia o tipo e o desfecho, mas
não o destinatário — com 4 disparos de boas-vindas no ar e um falhando, o
operador não tinha COMO saber qual conta ficou sem e-mail. Agora cada
linha carrega o vínculo com a conta do destinatário (FK: o endereço segue
morando na conta, o texto de erro continua mascarado sem e-mail cru).
Sucesso também entra: "enviei para quem?" é a mesma pergunta no dia
seguinte, e a tela do log passa a responder com busca pelo e-mail.
"""

from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from shared.models import LogEnvio
from shared.tasks import send_email_task

User = get_user_model()


class DestinatarioNoLogTestCase(TestCase):
    """O gargalo de envio grava o destinatário em cada linha."""

    def setUp(self):
        self.user = User.objects.create_user('ana@exemplo.com', 'senha-forte-123')

    def test_sucesso_grava_o_destinatario(self):
        # user_id (fluxo de ativação) identifica a linha por padrão
        send_email_task.run('assunto', '<p>oi</p>', ['ana@exemplo.com'], user_id=self.user.pk)

        log = LogEnvio.objects.get()
        self.assertEqual(log.destinatario, self.user)

    def test_falha_permanente_grava_o_destinatario(self):
        # o caso que originou a bronca: a falha precisa dizer QUAL envio foi
        send_email_task.push_request(retries=send_email_task.max_retries)
        try:
            with (
                mock.patch(
                    'shared.tasks.EmailMultiAlternatives',
                    side_effect=RuntimeError('cota esgotada'),
                ),
                mock.patch('shared.tasks._enviar_alerta_falha'),
                self.assertRaises(RuntimeError),
            ):
                send_email_task.run('assunto', 'corpo', ['ana@exemplo.com'], user_id=self.user.pk)
        finally:
            send_email_task.pop_request()

        log = LogEnvio.objects.get(status=LogEnvio.Status.FALHA_PERMANENTE)
        self.assertEqual(log.destinatario, self.user)

    def test_destinatario_id_sem_user_id_nao_toca_a_flag_de_ativacao(self):
        # boas-vindas identifica a linha com destinatario_id, SEM acender
        # o registro de "e-mail de ativação não entregue": a flag é do
        # fluxo de ativação, a falha de boas-vindas fica identificada no
        # próprio log (linha + alerta apontando para o admin)
        send_email_task.run(
            'assunto', '<p>oi</p>', ['ana@exemplo.com'],
            destinatario_id=self.user.pk,
        )

        log = LogEnvio.objects.get()
        self.assertEqual(log.destinatario, self.user)
        self.user.refresh_from_db()
        self.assertFalse(self.user.activation_email_failed)


class ResetGravaDestinatarioTestCase(TestCase):
    def test_reset_publico_liga_a_linha_a_conta(self):
        # o reset também é disparo identificado: "o link de reset chegou?"
        # passa a ser pergunta respondível por conta. Exercita a ROTA
        # pública: o formulário sozinho exige a requisição (o domínio do
        # e-mail sai dela).
        user = User.objects.create_user('ana@exemplo.com', 'senha-forte-123')

        response = self.client.post(
            reverse('password_reset'), {'email': 'ana@exemplo.com'},
        )

        self.assertRedirects(response, reverse('password_reset_done'))
        log = LogEnvio.objects.get(tipo='reset')
        self.assertEqual(log.destinatario, user)


class LogDeEnvioNoAdminTestCase(TestCase):
    """A tela do log responde "para quem foi" — inclusive sucesso."""

    def setUp(self):
        self.superuser = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.superuser)

    def test_linha_mostra_o_destinatario_com_link_para_a_conta(self):
        user = User.objects.create_user('ana@exemplo.com', 'senha-forte-123')
        LogEnvio.objects.create(
            tipo='boas_vindas', status=LogEnvio.Status.SUCESSO, destinatario=user,
        )

        response = self.client.get(reverse('admin:shared_logenvio_changelist'))

        self.assertContains(response, 'ana@exemplo.com')
        # link para a ficha da conta: quem lê o log chega ao destinatário
        self.assertContains(response, f'/admin/accounts/user/{user.pk}/change/')

    def test_busca_pelo_e_mail_do_destinatario_encontra_a_linha(self):
        # "enviei para o João?" — a busca pelo e-mail responde na hora
        ana = User.objects.create_user('ana@exemplo.com', 'senha-forte-123')
        bruna = User.objects.create_user('bruna@exemplo.com', 'senha-forte-123')
        LogEnvio.objects.create(
            tipo='boas_vindas', status=LogEnvio.Status.SUCESSO, destinatario=ana,
        )
        LogEnvio.objects.create(
            tipo='reset', status=LogEnvio.Status.SUCESSO, destinatario=bruna,
        )

        response = self.client.get(
            reverse('admin:shared_logenvio_changelist'), {'q': 'ana@exemplo.com'},
        )

        self.assertEqual(response.status_code, 200)
        linhas = response.context['cl'].queryset
        self.assertEqual(linhas.count(), 1)
        self.assertEqual(linhas.get().destinatario, ana)
