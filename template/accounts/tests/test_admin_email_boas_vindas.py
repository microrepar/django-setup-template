"""Action do admin: e-mail de boas-vindas com link de acesso.

A conta criada pelo admin nasce com senha provisória que nunca precisa sair
do servidor: o e-mail entrega um link de definição de senha — o mesmo
mecanismo do "Esqueci minha senha" — e a senha real é escolhida pela própria
pessoa no link. Contratos testados: o link presente no e-mail FUNCIONA no
fluxo de reset existente (token do gerador padrão, id do usuário
selecionado), a fila de envio (fronteira externa) recebe o disparo com o tipo
certo, e a action pula com relato honesto quem não tem porta de entrada no
sistema (desativados, sem permissão de equipe) e recusa quando a cota de
envios do dia está esgotada.
"""

import re
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.test import TestCase
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode

User = get_user_model()

URL_CHANGELIST = '/admin/accounts/user/'

# O link absoluto sai com a base do ambiente (SITE_URL): o regex captura
# uid e token para o teste validar o par contra o gerador padrão do reset.
PADRAO_LINK = re.compile(
    rf'{re.escape(settings.SITE_URL)}/accounts/reset/'
    r'(?P<uidb64>[^/"]+)/(?P<token>[^/"]+)/'
)


class EnvioEmailAcessoTestCase(TestCase):
    """O e-mail sai para o usuário selecionado com link válido de reset."""

    def setUp(self):
        self.superuser = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.superuser)

    def test_action_aparece_no_seletor_da_lista(self):
        # página sem entrada é página que ninguém acha: a action precisa
        # estar no dropdown "Ação" da lista de usuários
        response = self.client.get(URL_CHANGELIST)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="enviar_email_acesso"')
        self.assertContains(response, 'Enviar e-mail de boas-vindas com link de acesso')

    @mock.patch('accounts.admin.send_email_task.delay')
    def test_e_mail_enfileirado_para_o_usuario_selecionado(self, delay):
        destinatario = User.objects.create_user(
            'novo@exemplo.com', 'senha-forte-123', is_staff=True,
        )

        # action que devolve None ganha redirect do admin de volta para a
        # própria lista: follow=True acompanha e as mensagens renderizam
        # na página de destino
        response = self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [str(destinatario.pk)],
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(delay.call_count, 1)
        # destinatário é o usuário selecionado — e só ele
        self.assertEqual(delay.call_args.args[2], ['novo@exemplo.com'])
        # o disparo é identificável no log de envios (alerta de falha e
        # digest diário) sem PII
        self.assertEqual(delay.call_args.kwargs.get('tipo'), 'boas_vindas')
        # e a linha do log carrega o vínculo com a CONTA: "qual envio foi
        # esse?" precisa de resposta na falha E no sucesso
        self.assertEqual(delay.call_args.kwargs.get('destinatario_id'), destinatario.pk)

    @mock.patch('accounts.admin.send_email_task.delay')
    def test_link_do_e_mail_e_valido_no_fluxo_de_reset(self, delay):
        # o coração da action: o link dentro do e-mail tem que funcionar na
        # tela "definir nova senha" que já existe — token do gerador padrão
        # amarrado ao usuário selecionado. Link inválido = acesso que não
        # abre e admin achando que entregou.
        destinatario = User.objects.create_user(
            'novo@exemplo.com', 'senha-forte-123', is_staff=True,
        )

        self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [str(destinatario.pk)],
        })

        corpo = delay.call_args.args[1]
        match = PADRAO_LINK.search(corpo)
        self.assertIsNotNone(match, f'link não encontrado no corpo: {corpo!r}')
        # o uid decodifica para o usuário selecionado
        uid_decodificado = force_str(urlsafe_base64_decode(match.group('uidb64')))
        self.assertEqual(uid_decodificado, str(destinatario.pk))
        # e o token passa na checagem do gerador do reset público
        self.assertTrue(
            default_token_generator.check_token(destinatario, match.group('token'))
        )

    @mock.patch('accounts.admin.send_email_task.delay')
    def test_assunto_e_corpo_carregam_marca_pessoa_e_botao(self, delay):
        destinatario = User.objects.create_user(
            'novo@exemplo.com', 'senha-forte-123', first_name='Novo', is_staff=True,
        )

        self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [str(destinatario.pk)],
        })

        assunto = delay.call_args.args[0]
        corpo = delay.call_args.args[1]
        # a marca no assunto identifica a origem quando vários ambientes
        # compartilham a caixa de entrada (mesma razão do SITE_NAME nos
        # demais disparos automáticos)
        self.assertIn(settings.SITE_NAME, assunto)
        self.assertIn('acesso', assunto)
        # o corpo chama a pessoa pelo nome (saudação completa, não só o
        # nome em qualquer lugar) e oferece a ação: definir a senha
        self.assertIn('Olá, Novo,', corpo)
        self.assertIn('Definir senha e acessar', corpo)


class PulosERelatoHonestoTestCase(TestCase):
    """Quem não tem porta de entrada não recebe e-mail — e o admin fica
    sabendo. Enviar para quem não pode entrar seria prometer acesso que
    não existe: o próprio Django se recusa a mandar reset de senha para
    conta desativada, e conta sem permissão de equipe não tem onde logar
    (a única porta do sistema é o admin)."""

    def setUp(self):
        self.superuser = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.superuser)

    @mock.patch('accounts.admin.send_email_task.delay')
    def test_usuario_desativado_e_ignorado_com_relato(self, delay):
        usuario = User.objects.create_user(
            'inativo@exemplo.com', 'senha-forte-123', is_staff=True,
            is_active=False,
        )

        response = self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [str(usuario.pk)],
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        delay.assert_not_called()
        self.assertContains(response, 'Nenhum e-mail enviado.')
        self.assertContains(response, 'Ignorados: 1 desativado.')

    @mock.patch('accounts.admin.send_email_task.delay')
    def test_usuario_sem_permissao_de_equipe_e_ignorado_com_relato(self, delay):
        usuario = User.objects.create_user(
            'semstaff@exemplo.com', 'senha-forte-123', is_staff=False,
        )

        response = self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [str(usuario.pk)],
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        delay.assert_not_called()
        self.assertContains(response, 'Nenhum e-mail enviado.')
        self.assertContains(response, 'Ignorados: 1 sem permissão de equipe.')
        # a mensagem não só informa o pulo: orienta o próximo passo com o
        # rótulo que o campo tem de fato na tela do admin (pt-br)
        self.assertContains(
            response,
            'Para liberar o acesso, marque a opção membro da equipe na conta.',
        )

    @mock.patch('accounts.admin.send_email_task.delay')
    def test_selecao_misturada_envia_somente_os_validos(self, delay):
        valida = User.objects.create_user(
            'ana@exemplo.com', 'senha-forte-123', is_staff=True,
        )
        inativa = User.objects.create_user(
            'bruno@exemplo.com', 'senha-forte-123', is_staff=True,
            is_active=False,
        )
        sem_equipe = User.objects.create_user(
            'carla@exemplo.com', 'senha-forte-123', is_staff=False,
        )

        response = self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [str(valida.pk), str(inativa.pk), str(sem_equipe.pk)],
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(delay.call_count, 1)
        self.assertEqual(delay.call_args.args[2], ['ana@exemplo.com'])
        # o relato é completo: o que saiu (COM os endereços — feedback
        # imediato de "acabei de enviar para quem?") e o que foi pulado
        # com o motivo
        self.assertContains(
            response,
            'E-mail de boas-vindas enfileirado para 1 usuário: ana@exemplo.com.',
        )
        self.assertContains(
            response, 'Ignorados: 1 sem permissão de equipe, 1 desativado.'
        )


class CotaDeEnvioTestCase(TestCase):
    """Sem cota na fila de envio, nada sai — e o admin fica sabendo na hora.

    O mesmo gate síncrono do cadastro e do reset público: enfileirar N
    disparos destinados a morrer no worker é responder "enviamos" para
    e-mails que nunca chegam.
    """

    def setUp(self):
        self.superuser = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.superuser)

    @mock.patch('accounts.admin.send_email_task.delay')
    @mock.patch('accounts.admin.quota_chain_available', return_value=False)
    def test_cota_esgotada_nada_enfileira_e_avisa(self, quota, delay):
        User.objects.create_user('ana@exemplo.com', 'senha-forte-123', is_staff=True)
        User.objects.create_user('bruno@exemplo.com', 'senha-forte-123', is_staff=True)

        response = self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [
                str(User.objects.get(email='ana@exemplo.com').pk),
                str(User.objects.get(email='bruno@exemplo.com').pk),
            ],
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        delay.assert_not_called()
        # a checagem considera o lote inteiro: cota para 1 com 2 na fila é
        # metade dos e-mails morrendo no worker
        quota.assert_called_once_with(2)
        self.assertContains(
            response, 'A capacidade diária de envios do sistema foi esgotada.'
        )
        self.assertContains(response, 'Nenhum e-mail foi enfileirado')


class EnvioIdentificaOOperadorTestCase(TestCase):
    """O disparo da action é auditável: quem acionou viaja no
    enfileiramento (operador_id) e a linha do log de envios nasce com o
    vínculo — sem ele, o log diz o destinatário e o desfecho, mas a
    autoria do clique fica perdida."""

    def setUp(self):
        self.superuser = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.superuser)

    @mock.patch('accounts.admin.send_email_task.delay')
    def test_o_envio_da_action_leva_o_operador(self, delay):
        destinatario = User.objects.create_user(
            'novo@exemplo.com', 'senha-forte-123', is_staff=True,
        )

        self.client.post(URL_CHANGELIST, {
            'action': 'enviar_email_acesso',
            '_selected_action': [str(destinatario.pk)],
        })

        # o operador é quem acionou a action (request.user): a linha do
        # log de envios grava o vínculo com a conta dele
        self.assertEqual(
            delay.call_args.kwargs.get('operador_id'), self.superuser.pk
        )
