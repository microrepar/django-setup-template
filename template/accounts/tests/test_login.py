from axes.models import AccessAttempt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

User = get_user_model()

PASSWORD = 'senha-forte-123'


class AdminLoginTestCase(TestCase):
    """O login oficial é o do admin (/admin/login/): só staff entra — e as
    rotas públicas antigas (/ e /accounts/login/) saem de cena."""

    def setUp(self):
        self.staff = User.objects.create_superuser(
            'chefe@exemplo.com', PASSWORD, first_name='Chefe',
        )
        self.comum = User.objects.create_user(
            'Usuario@Exemplo.com', PASSWORD, first_name='Usuário',
            email_verified=True,
        )

    def post_login(self, email, password=PASSWORD, **extra):
        # O campo do formulário do admin também se chama 'username' mesmo
        # com USERNAME_FIELD=email.
        return self.client.post(
            reverse('admin:login'), {'username': email, 'password': password}, **extra
        )

    def test_login_com_email_cadastrado_entrar_no_admin(self):
        response = self.post_login('chefe@exemplo.com')

        self.assertRedirects(response, reverse('admin:index'))
        self.assertEqual(int(self.client.session['_auth_user_id']), self.staff.pk)

    def test_login_e_case_insensitive(self):
        response = self.post_login('CHEFE@EXEMPLO.COM')

        self.assertRedirects(response, reverse('admin:index'))
        self.assertEqual(int(self.client.session['_auth_user_id']), self.staff.pk)

    def test_usuario_comum_nao_entrar_no_admin(self):
        # senha correta não basta: o formulário do admin exige staff — o
        # usuário comum autentica mas não ganha sessão nem chega ao índice
        response = self.post_login('usuario@exemplo.com')

        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

        # e o índice do admin segue trancado para ele
        response = self.client.get(reverse('admin:index'))
        self.assertRedirects(response, '/admin/login/?next=/admin/')

    def test_usuario_comum_recebe_mensagem_clara_de_falta_de_staff(self):
        # credenciais corretas sem staff: o texto padrão do admin diz "e-mail
        # e senha incorretos para uma conta de equipe", que parece senha
        # perdida e induz redefinição à toa — a mensagem nomeia o motivo real
        response = self.post_login('usuario@exemplo.com')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'não tem permissão de acesso')
        self.assertNotContains(response, 'sensíveis a maiúsculas')

    def test_conta_nao_verificada_recebe_mensagem_de_ativacao(self):
        # sem staff E sem e-mail verificado: o problema real é a ativação
        # pendente — a mensagem de falta de staff induziria a pedir uma
        # liberação de equipe que não resolve nada
        User.objects.create_user('pendente@exemplo.com', PASSWORD, first_name='Pendente')
        response = self.post_login('pendente@exemplo.com')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'A sua conta ainda não foi ativada. Acesse o link enviado para o '
            'e-mail informado no cadastro para ativar a conta.',
        )
        self.assertNotContains(response, 'não tem permissão de acesso')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_mensagem_de_ativacao_nao_aparece_para_email_verificado(self):
        # a mensagem de ativação é exclusiva do e-mail não verificado: para
        # o verificado sem staff, o motivo real continua sendo a falta de
        # permissão de acesso
        response = self.post_login('usuario@exemplo.com')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'não tem permissão de acesso')
        self.assertNotContains(response, 'ainda não foi ativada')

    def test_staff_nao_verificado_continua_logando(self):
        # o gate de verificação não pode trancar o admin: contas de
        # createsuperuser nascem sem e-mail verificado e o administrador
        # precisa entrar nele
        staff = User.objects.create_superuser('novato@exemplo.com', PASSWORD)
        self.assertFalse(staff.email_verified)

        response = self.post_login('novato@exemplo.com')

        self.assertRedirects(response, reverse('admin:index'))
        self.assertEqual(int(self.client.session['_auth_user_id']), staff.pk)

    def test_senha_errada_falha(self):
        response = self.post_login('chefe@exemplo.com', password='senha-errada')

        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_falha_mantem_email_preenchido(self):
        # o erro é da senha: apagar o e-mail digitado só atrapalha quem
        # errou a senha e acerta o restante
        response = self.post_login('chefe@exemplo.com', password='senha-errada')

        self.assertContains(response, 'value="chefe@exemplo.com"')

    def test_login_page_traz_a_marca(self):
        # o admin não pode anunciar "Administração do Django": a identidade
        # do sistema é a marca do projeto (SITE_NAME)
        response = self.client.get(reverse('admin:login'))

        self.assertContains(response, settings.SITE_NAME)
        self.assertNotContains(response, 'Administração do Django')

    def test_accounts_login_responde_404(self):
        # o login próprio do app saiu de cena: o único login é o do admin
        response = self.client.get('/accounts/login/')

        self.assertEqual(response.status_code, 404)

    def test_raiz_redireciona_para_o_login_do_admin(self):
        # a home pública deixou de existir: a raiz aponta quem chega para
        # o login do admin
        response = self.client.get('/')

        self.assertRedirects(response, reverse('admin:login'))


class BruteForceLockoutTestCase(TestCase):
    """django-axes: 5 tentativas falhas do mesmo IP bloqueiam o login por
    1 hora — inclusive no login do admin, que é o único login do sistema.
    O bloqueio só protege de verdade se o IP contado for o real — por isso
    o X-Forwarded-For forjado (fora de TRUST_PROXY) não pode fabricar um
    "cliente novo" a cada tentativa."""

    def setUp(self):
        self.user = User.objects.create_superuser('usuario@exemplo.com', PASSWORD)

    def post_login(self, password='senha-errada', **extra):
        return self.client.post(
            reverse('admin:login'), {'username': 'usuario@exemplo.com', 'password': password}, **extra
        )

    def test_falha_grava_o_email_na_tentativa(self):
        # o e-mail digitado viaja na chave interna "username" do formulário;
        # o padrão do axes 8 deriva o campo de User.USERNAME_FIELD ("email")
        # e gravaria username NULL — o bloqueio cairia só no IP e o
        # `axes_reset_username <e-mail>` nunca encontraria nada ("No attempts found")
        self.post_login()

        attempt = AccessAttempt.objects.get()
        self.assertEqual(attempt.username, 'usuario@exemplo.com')

    def test_login_com_sucesso_zera_o_contador_de_falhas(self):
        # AXES_RESET_ON_SUCCESS (B4 do review de novembro): o contador é
        # por IP, e IP é compartilhado no mundo real (NAT, VPN, proxy da
        # empresa) — sem o reset, as falhas de hoje somam com as de semanas
        # atrás e o legítimo que lembra a senha toma 1h de bloqueio na 5ª
        # errata de meses. O reset só acontece com CREDENCIAIS CORRETAS:
        # o atacante que erra nunca zera o próprio contador.
        self.post_login()  # 1 falha hoje
        self.post_login()
        self.post_login(password=PASSWORD)  # sucesso: contador volta a zero

        self.post_login()  # falha pós-sucesso: conta de novo a partir de 1
        self.assertEqual(AccessAttempt.objects.get().failures_since_start, 1)
        # e o limite inteiro continua disponível, não 4 restantes de um
        # contador que nunca esvaziou
        self.assertLess(1, settings.AXES_FAILURE_LIMIT)

    def test_quinta_falha_bloqueia_proxima_tentativa(self):
        # antes do limite, as falhas exibem o erro normal do formulário...
        for _ in range(settings.AXES_FAILURE_LIMIT - 1):
            response = self.post_login()
            self.assertEqual(response.status_code, 200)

        # ...a tentativa que ATINGE o limite já vem bloqueada (429 com a página)
        response = self.post_login()
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'CONTA BLOQUEADA', status_code=429)

        # e o bloqueio persiste na seguinte, MESMO com a senha correta
        response = self.post_login(password=PASSWORD)

        self.assertEqual(response.status_code, 429)

    def test_xff_forjado_nao_desvia_o_bloqueio(self):
        # atacante renovando o X-Forwarded-For a cada tentativa: sem
        # TRUST_PROXY o IP contado é o REMOTE_ADDR, então o bloqueio cai
        # mesmo assim — é a razão de existir da fonte única de IP
        for i in range(settings.AXES_FAILURE_LIMIT):
            self.post_login(HTTP_X_FORWARDED_FOR=f'10.0.0.{i}')

        response = self.post_login(password=PASSWORD)

        self.assertEqual(response.status_code, 429)

    @override_settings(TRUST_PROXY=True, TRUSTED_PROXY_NET='172.16.0.0/12')
    def test_xff_renovado_fora_da_rede_de_proxies_nao_desvia_o_bloqueio(self):
        # M3 do code review de novembro, na topologia de produção (atrás do
        # nginx, TRUST_PROXY=True): quem alcança o web DIRETO — REMOTE_ADDR
        # fora do CIDR dos proxies (o test client é 127.0.0.1) — renova o
        # XFF a cada tentativa e o bloqueio cai mesmo assim: a rede de
        # proxies descarta o header forjado e cada tentativa conta como o
        # mesmo REMOTE_ADDR
        for i in range(settings.AXES_FAILURE_LIMIT):
            self.post_login(HTTP_X_FORWARDED_FOR=f'10.0.0.{i}')

        response = self.post_login(password=PASSWORD)

        self.assertEqual(response.status_code, 429)

    def test_bloqueio_e_apenas_por_ip_nunca_por_email(self):
        # B5 do review de novembro: a chave do lockout é SÓ o IP (default do
        # axes, AXES_LOCKOUT_PARAMETERS=['ip_address']) — o e-mail é
        # GRAVADO na tentativa (para o axes_reset_username encontrar) mas
        # NÃO entra na chave. Bloquear por username daria a qualquer um um
        # botão de travar a conta alheia conhecendo o e-mail da vítima
        # (negação de serviço trivial) — por isso a semântica é IP-only e
        # este teste piná: se uma major do axes mudar o default de
        # AXES_LOCKOUT_PARAMETERS, a suíte acusa antes do deploy.
        self.assertEqual(
            getattr(settings, 'AXES_LOCKOUT_PARAMETERS', None) or ['ip_address'],
            ['ip_address'],
        )
        # e o comportamento acompanha a config: 5 falhas de IPs DIFERENTES
        # no MESMO e-mail não bloqueiam — cada IP tem contador próprio
        for i in range(settings.AXES_FAILURE_LIMIT):
            self.client.post(
                reverse('admin:login'),
                {'username': 'usuario@exemplo.com', 'password': 'senha-errada'},
                REMOTE_ADDR=f'203.0.113.{i}',
            )

        response = self.client.post(
            reverse('admin:login'),
            {'username': 'usuario@exemplo.com', 'password': PASSWORD},
            REMOTE_ADDR='203.0.113.99',  # IP novo: contador zerado
        )

        self.assertEqual(response.status_code, 302)  # loga — e-mail não é chave
