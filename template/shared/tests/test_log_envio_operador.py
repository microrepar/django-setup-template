"""A linha do log identifica QUEM acionou o disparo (decisão 08/12/2026).

O log respondia "qual envio foi esse?" (destinatário) e "como terminou"
(status), mas não "quem disparou" — o superusuário que acionava a action
de boas-vindas clicava e a autoria se perdia. Agora a action passa o
operador no enfileiramento (operador_id) e a linha grava o vínculo com a
conta dele: mesmo desenho do destinatário — FK, o endereço mora na ficha
da conta, o log sem PII. Fluxos públicos (ativação, reset) seguem sem
operador: ninguém clicou, e None é a resposta honesta.

A ficha do log (changeform) exibe a data de criação e o operador — log de
auditoria precisa responder sozinho QUANDO e QUEM, sem consultas cruzadas.
"""

from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from shared.models import LogEnvio
from shared.tasks import send_email_task

User = get_user_model()


class OperadorNoLogTestCase(TestCase):
    """O gargalo de envio grava o operador, quando o disparo tem um."""

    def setUp(self):
        self.operador = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.destinatario = User.objects.create_user(
            'ana@exemplo.com', 'senha-forte-123',
        )

    def test_sucesso_grava_o_operador(self):
        send_email_task.run(
            'assunto', '<p>oi</p>', ['ana@exemplo.com'],
            destinatario_id=self.destinatario.pk,
            operador_id=self.operador.pk,
        )

        log = LogEnvio.objects.get()
        self.assertEqual(log.operador, self.operador)

    def test_falha_permanente_grava_o_operador(self):
        # o caso em que a autoria mais importa: o envio morreu — quem
        # acionou precisa ser identificável na própria linha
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
                send_email_task.run(
                    'assunto', 'corpo', ['ana@exemplo.com'],
                    destinatario_id=self.destinatario.pk,
                    operador_id=self.operador.pk,
                )
        finally:
            send_email_task.pop_request()

        log = LogEnvio.objects.get(status=LogEnvio.Status.FALHA_PERMANENTE)
        self.assertEqual(log.operador, self.operador)

    def test_fluxo_publico_segue_sem_operador(self):
        # ativação/reset não têm quem clicou: a linha nasce sem operador
        send_email_task.run('assunto', '<p>oi</p>', ['ana@exemplo.com'])

        log = LogEnvio.objects.get()
        self.assertIsNone(log.operador)


class FichaDoLogNoAdminTestCase(TestCase):
    """A ficha (changeform) do log mostra a data de criação e o operador:
    log é auditoria — a linha precisa responder sozinha, sem consultas
    cruzadas, QUANDO aconteceu e QUEM acionou."""

    def setUp(self):
        self.superuser = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.destinatario = User.objects.create_user(
            'ana@exemplo.com', 'senha-forte-123',
        )
        self.log = LogEnvio.objects.create(
            tipo='boas_vindas',
            status=LogEnvio.Status.SUCESSO,
            destinatario=self.destinatario,
            operador=self.superuser,
        )
        self.client.force_login(self.superuser)

    def test_lista_mostra_o_operador_com_link_para_a_ficha(self):
        response = self.client.get(reverse('admin:shared_logenvio_changelist'))

        self.assertContains(response, 'root@exemplo.com')
        # link para a ficha da conta do operador
        self.assertContains(
            response, f'/admin/accounts/user/{self.superuser.pk}/change/'
        )

    def test_ficha_exibe_data_de_criacao_destinatario_e_operador(self):
        # o log não se edita (auditoria): a ficha abre para leitura.
        # created_at é auto_now_add e não entra no form por padrão — sem
        # readonly_fields explícito, a data nem apareceria
        response = self.client.get(
            reverse('admin:shared_logenvio_change', args=[self.log.pk])
        )

        self.assertEqual(response.status_code, 200)
        # os dois vínculos, como links para as fichas das contas
        self.assertContains(response, 'ana@exemplo.com')
        self.assertContains(response, 'root@exemplo.com')
        # a data de criação está renderizada na ficha (o nome do campo
        # entre os campos do adminform, formato de data à parte)
        nomes = [
            campo.field['name']
            for fieldset in response.context['adminform']
            for linha in fieldset
            for campo in linha
        ]
        self.assertIn('created_at', nomes)
        self.assertIn('operador_curto', nomes)
        # somente leitura: a ficha não oferece salvar
        self.assertNotContains(response, 'name="_save"')
