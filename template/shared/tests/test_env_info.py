from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

User = get_user_model()

URL_ENV_INFO = '/admin/env-info/'


class EnvInfoGateTestCase(TestCase):
    """/admin/env-info/ expõe config do .env somente para superusuário.

    O staff comum já entra no admin por padrão — o gate desta página tem
    que ser mais estreito que o do admin: só superusuário.
    """

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_user(
            'super@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        cls.staff = User.objects.create_user(
            'staff@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
        )

    def test_superuser_ve_valores_efetivos(self):
        self.client.force_login(self.superuser)

        response = self.client.get(URL_ENV_INFO)

        self.assertEqual(response.status_code, 200)
        # valor efetivo (o que o sistema roda no startup), não o cru do .env
        self.assertContains(response, settings.EMAIL_BACKEND)
        self.assertContains(response, settings.DEFAULT_FROM_EMAIL)
        # rótulo legível ao lado do nome técnico da variável
        self.assertContains(response, 'Backend de e-mail')
        self.assertContains(response, 'URL do site')

    def test_pagina_mantem_o_cabecalho_e_a_sidebar_do_admin(self):
        # cada_context alimenta has_permission (user-tools do cabeçalho) e
        # available_apps (sidebar): sem ele, o admin "some" na página
        self.client.force_login(self.superuser)

        response = self.client.get(URL_ENV_INFO)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'user-tools')
        self.assertContains(response, 'Encerrar sessão')
        self.assertContains(response, '/admin/accounts/')

    def test_ambiente_logico_aparece_com_rotulo(self):
        # o ambiente (PROD/HOMOLOG/DEV) é a variável que arma o fail-fast de
        # cookies Secure — quem olha a página precisa saber em qual está
        self.client.force_login(self.superuser)

        with override_settings(AMBIENTE='HOMOLOG'):
            response = self.client.get(URL_ENV_INFO)

        self.assertContains(response, 'Ambiente lógico')
        self.assertContains(response, 'HOMOLOG')

    def test_site_name_aparece_como_linha_da_tabela(self):
        # a marca é exibida por allowlist: sem entrada em ENV_INFO_VARS, a
        # variável não ganha linha na página (o cabeçalho do admin até
        # mostra a marca, mas a tabela é o inventário do .env). A asserção
        # mira o rótulo+nome técnico da LINHA, não o valor — o valor
        # (SITE_NAME) também aparece no site_header e passaria de graça.
        self.client.force_login(self.superuser)

        response = self.client.get(URL_ENV_INFO)

        self.assertContains(
            response, 'Nome do sistema <small>(SITE_NAME)</small>'
        )
        self.assertContains(response, f'<td>{settings.SITE_NAME}</td>')

    def test_timeout_email_com_unidade_no_valor_e_rotulo_limpo(self):
        # a unidade vive no fim do valor ("30 s"), não no meio do rótulo
        self.client.force_login(self.superuser)

        response = self.client.get(URL_ENV_INFO)

        self.assertContains(response, 'Timeout de e-mail <small>(EMAIL_TIMEOUT)</small>')
        self.assertNotContains(response, 'Timeout de e-mail (s)')
        self.assertContains(response, ' s</td>')

    def test_valor_nao_definido_nao_ganha_unidade(self):
        # variável vazia/ausente exibe "(não definida)" limpo — nunca
        # "(não definida) s".
        self.client.force_login(self.superuser)

        with override_settings(EMAIL_TIMEOUT=''):
            response = self.client.get(URL_ENV_INFO)

        self.assertNotContains(response, '(não definida) s')
        self.assertContains(response, '(não definida)')

    def test_staff_sem_superuser_recebe_403(self):
        self.client.force_login(self.staff)

        response = self.client.get(URL_ENV_INFO)

        self.assertEqual(response.status_code, 403)

    def test_anonimo_e_mandado_para_o_login_do_admin(self):
        response = self.client.get(URL_ENV_INFO)

        self.assertEqual(response.status_code, 302)
        self.assertIn('/admin/login/', response['Location'])

    def test_allowlist_fechada_nao_vaza_nada_fora(self):
        # regra: exibição por allowlist fixo em código — nada além dele pode
        # aparecer na página, nem por acidente (SECRET_KEY, senha SMTP etc.)
        self.client.force_login(self.superuser)

        response = self.client.get(URL_ENV_INFO)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'SECRET_KEY')
        self.assertNotContains(response, 'EMAIL_HOST')
        self.assertNotContains(response, 'PASSWORD')

    def test_valor_vazio_aparece_como_nao_definida(self):
        self.client.force_login(self.superuser)

        with override_settings(SEND_TEST_EMAIL_TO=''):
            response = self.client.get(URL_ENV_INFO)

        self.assertContains(response, '(não definida)')

    def test_destinos_de_suporte_aparecem_como_lista_legivel(self):
        # SEND_SUPPORT_EMAIL_TO é uma lista no settings: a página mostra os
        # endereços separados por vírgula — nunca a representação Python
        self.client.force_login(self.superuser)

        with override_settings(
            SEND_SUPPORT_EMAIL_TO=['a@exemplo.gov.br', 'b@exemplo.gov.br']
        ):
            response = self.client.get(URL_ENV_INFO)

        self.assertContains(
            response, 'E-mails de suporte <small>(SEND_SUPPORT_EMAIL_TO)</small>'
        )
        self.assertContains(response, 'a@exemplo.gov.br, b@exemplo.gov.br')
        self.assertNotContains(response, "['a@exemplo")


class EnvInfoEntradaNoIndiceTestCase(TestCase):
    """A home do admin deve apontar a página — só para superusuário.

    Página sem entrada no índice é página que ninguém acha. E o staff não
    pode ver a entrada, porque não pode abrir a página (gate de superusuário).
    """

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_user(
            'super@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        cls.staff = User.objects.create_user(
            'staff@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
        )

    def test_superusuario_ve_entrada_na_home_do_admin(self):
        self.client.force_login(self.superuser)

        response = self.client.get('/admin/')

        self.assertEqual(response.status_code, 200)
        # {% url %} resolve para o path: o que aparece no HTML é o href
        self.assertContains(response, '/admin/env-info/')
        self.assertContains(response, 'Configuração do ambiente')
        # o título do bloco é link de verdade, como o dos apps (clicável)
        self.assertContains(
            response, '<a class="section" href="/admin/env-info/">Configuração</a>'
        )

    def test_entrada_nao_vaza_para_as_paginas_de_app(self):
        # app_index.html estende admin/index.html: sem o guard de home, o
        # bloco aparece junto ao app selecionado em TODAS as páginas de app
        self.client.force_login(self.superuser)

        response = self.client.get('/admin/accounts/')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '/admin/env-info/')
        self.assertNotContains(response, '>Configuração<')

    def test_staff_nao_ve_entrada_na_home_do_admin(self):
        self.client.force_login(self.staff)

        response = self.client.get('/admin/')

        self.assertNotContains(response, '/admin/env-info/')


class EnvInfoEntradaNaSidebarTestCase(TestCase):
    """A sidebar (páginas internas do admin) também deve apontar a página.

    Quem opera por dentro do admin (mudar um modelo) raramente volta à home —
    sem entrada na sidebar, a página é inachável no dia a dia. E o staff não
    pode ver a entrada, porque não pode abrir a página (gate de superusuário).
    """

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_user(
            'super@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        cls.staff = User.objects.create_user(
            'staff@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
        )

    def test_superusuario_ve_entrada_na_sidebar_de_pagina_de_modelo(self):
        self.client.force_login(self.superuser)

        response = self.client.get('/admin/accounts/user/')

        self.assertEqual(response.status_code, 200)
        # título clicável, mesmo padrão dos apps na sidebar
        self.assertContains(
            response, '<a class="section" href="/admin/env-info/">Configuração</a>'
        )

    def test_staff_nao_ve_entrada_na_sidebar(self):
        # password_change: página que qualquer staff autenticado alcança
        self.client.force_login(self.staff)

        response = self.client.get('/admin/password_change/')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '/admin/env-info/')
