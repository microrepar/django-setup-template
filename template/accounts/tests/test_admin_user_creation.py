from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

User = get_user_model()

DADOS_CRIACAO = {
    'email': 'criado@exemplo.com',
    'first_name': 'Criado',
    'last_name': 'No Admin',
    'password1': 'senha-forte-123',
    'password2': 'senha-forte-123',
}


class CriacaoUsuarioNoAdminTestCase(TestCase):
    """Criação de usuário no admin não fica presa à cota de envio para o
    superuser: o admin não dispara e-mail de ativação (a conta nasce com a
    senha definida no formulário) — o gate de cota protege o cadastro
    público, que depende do link. Sem a exceção, a operação fica impedida
    de criar conta enquanto a cota diária estiver esgotada.
    """

    def setUp(self):
        self.superuser = User.objects.create_user(
            'root@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )

    @mock.patch('accounts.forms.quota_chain_available', return_value=False)
    def test_superuser_cria_usuario_com_a_cota_esgotada(self, _gate):
        self.client.force_login(self.superuser)

        response = self.client.post(reverse('admin:accounts_user_add'), DADOS_CRIACAO)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(email='criado@exemplo.com').exists())

    @mock.patch('accounts.forms.quota_chain_available', return_value=False)
    def test_staff_sem_superuser_continua_condicionado_a_cota(self, _gate):
        staff = User.objects.create_user(
            'staff@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=False,
        )
        # view/change junto com add: o UserAdmin nativo exige as três para
        # abrir o fluxo de criação (contrib/auth/admin.py nega add sem
        # change) — aqui o alvo é o gate de cota no formulário, não o
        # acesso à view
        staff.user_permissions.set(
            Permission.objects.filter(
                codename__in=('add_user', 'change_user', 'view_user'),
            ),
        )
        self.client.force_login(staff)

        response = self.client.post(reverse('admin:accounts_user_add'), DADOS_CRIACAO)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'capacidade diária de cadastros')
        self.assertFalse(User.objects.filter(email='criado@exemplo.com').exists())
