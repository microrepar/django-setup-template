from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

User = get_user_model()


class HistoricoUsuariosGruposTestCase(TestCase):
    """Histórico (django-simple-history) também para User e Group: acesso é
    coisa de curadoria de sistema — quem criou usuário, trocou permissão ou
    senha e quando. Senha NÃO vai para o snapshot (minimização: o hash mora
    só na tabela oficial; a troca aparece como linha sem valor). O login do
    Django atualiza last_login SEM registro (guarda no accounts/apps.py) —
    login puro não é mudança registrável. A composição de grupos é rastreada
    (m2m_fields): entrar/sair de grupo cria versão nova do usuário."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_user(
            'admin@exemplo.com',
            'senha-forte-123',
            email_verified=True,
            is_staff=True,
            is_superuser=True,
        )
        cls.curador = User.objects.create_user(
            'curador@exemplo.com', 'senha-forte-123',
        )
        cls.grupo = Group.objects.create(name='Curadoria')

    def test_mudanca_do_usuario_grava_historico(self):
        self.curador.is_staff = True
        self.curador.save()

        self.assertEqual(self.curador.history.count(), 2)
        self.assertTrue(self.curador.history.first().is_staff)

    def test_login_nao_grava_historico_mas_atualiza_last_login(self):
        # o login() do client dispara user_logged_in: o receiver do projeto
        # mantém o last_login em dia e marca skip_history_when_saving
        self.client.force_login(self.curador)
        self.curador.refresh_from_db()

        self.assertIsNotNone(self.curador.last_login)
        # login puro não é mudança registrável: nenhuma linha nova
        self.assertEqual(self.curador.history.count(), 1)

    def test_troca_de_senha_grava_sem_armazenar_hash(self):
        self.curador.set_password('outra-senha-forte')
        self.curador.save()

        self.assertEqual(self.curador.history.count(), 2)
        # o hash não é duplicado na tabela de auditoria
        self.assertFalse(any(
            f.name == 'password' for f in self.curador.history.model._meta.fields
        ))

    def test_mudanca_de_grupos_grava_historico(self):
        self.curador.groups.set([self.grupo])

        self.assertEqual(self.curador.history.count(), 2)
        registro = self.curador.history.first()
        # o espelho do through (UserGroups) expõe a FK como 'group'
        self.assertEqual(
            list(registro.groups.values_list('group_id', flat=True)),
            [self.grupo.pk],
        )

    def test_mudanca_de_grupo_grava_historico(self):
        self.grupo.name = 'Curadoria de Cartas'
        self.grupo.save()

        self.assertEqual(self.grupo.history.count(), 2)
        self.assertEqual(
            self.grupo.history.first().name, 'Curadoria de Cartas',
        )

    def test_edicao_no_admin_grava_historico_com_usuario(self):
        self.client.force_login(self.superuser)
        resposta = self.client.post(
            reverse('admin:auth_group_change', args=[self.grupo.pk]),
            {'name': 'Curadoria Renomeada', 'permissions': []},
        )

        self.assertEqual(resposta.status_code, 302)
        registro = self.grupo.history.first()
        self.assertEqual(registro.name, 'Curadoria Renomeada')
        self.assertEqual(registro.history_user_id, self.superuser.pk)

    def test_edicao_de_grupo_gera_motivo_automatico(self):
        """Sem campo de motivo no changeform (padrão automático): a
        renomeação do grupo gera o rótulo a partir dos campos alterados."""
        self.client.force_login(self.superuser)
        resposta = self.client.post(
            reverse('admin:auth_group_change', args=[self.grupo.pk]),
            {'name': 'Curadoria Renomeada', 'permissions': []},
        )

        self.assertEqual(resposta.status_code, 302)
        registro = self.grupo.history.first()
        self.assertEqual(registro.history_change_reason, 'Alterado: nome')

    def test_troca_de_senha_pela_tela_do_admin_grava_motivo(self):
        """A tela 'Alterar senha' do admin salva direto no form (sem
        passar pelo save_model): sem o form próprio marcando o motivo, a
        troca de senha ficaria com Change reason None."""
        self.client.force_login(self.superuser)
        resposta = self.client.post(
            reverse('admin:auth_user_password_change', args=[self.curador.pk]),
            {'password1': 'nova-senha-forte-123', 'password2': 'nova-senha-forte-123'},
        )

        self.assertEqual(resposta.status_code, 302)
        registro = self.curador.history.first()
        self.assertEqual(registro.history_change_reason, 'Alterado: Senha')

    def test_troca_de_senha_mostra_linha_mascarada_no_changes(self):
        """A senha é excluída do snapshot (não há valor antigo/novo para o
        diff): sem a linha mascarada, o Changes da troca de senha fica
        vazio e parece que nada mudou. A linha marca a troca sem expor
        valor."""
        usuario = User.objects.create_user(
            'senha-x@exemplo.com', 'senha-forte-123',
        )
        self.client.force_login(self.superuser)
        self.client.post(
            reverse('admin:auth_user_password_change', args=[usuario.pk]),
            {'password1': 'outra-senha-123', 'password2': 'outra-senha-123'},
        )
        resposta = self.client.get(
            reverse('admin:accounts_user_history', args=[usuario.pk]),
        )

        self.assertEqual(resposta.status_code, 200)
        registros = list(resposta.context['page_obj'].object_list)
        mudancas = list(registros[0].history_delta_changes)
        linha_senha = [c for c in mudancas if c['field'] == 'Senha']
        self.assertEqual(len(linha_senha), 1)
        self.assertEqual(linha_senha[0]['old'], '••••')
        self.assertEqual(linha_senha[0]['new'], '••••')

    def test_linha_de_senha_nao_oferece_reverter_e_normais_sim(self):
        """Linha de troca de senha não pode oferecer 'Revert': o snapshot
        não guarda senha, restaurar não teria efeito sobre ela. Linhas
        comuns do mesmo usuário continuam com o botão (e o revert não
        toca na senha — campos excluídos vêm do registro vivo)."""
        self.client.force_login(self.superuser)
        self.client.post(
            reverse('admin:auth_user_password_change', args=[self.curador.pk]),
            {'password1': 'senha-nova-123', 'password2': 'senha-nova-123'},
        )
        self.curador.is_staff = True
        self.curador.save()  # linha comum, com diff real

        linha_senha = self.curador.history.filter(
            history_change_reason='Alterado: Senha',
        ).first()
        self.assertIsNotNone(linha_senha)
        resposta_senha = self.client.get(
            reverse(
                'admin:accounts_user_simple_history',
                args=[self.curador.pk, linha_senha.pk],
            ),
        )
        self.assertEqual(resposta_senha.status_code, 200)
        # o botão de Revert (submit name="_save") não aparece na linha de senha
        self.assertNotIn('name="_save"', resposta_senha.content.decode())

        linha_comum = self.curador.history.exclude(
            history_change_reason='Alterado: Senha',
        ).first()
        resposta_comum = self.client.get(
            reverse(
                'admin:accounts_user_simple_history',
                args=[self.curador.pk, linha_comum.pk],
            ),
        )
        self.assertEqual(resposta_comum.status_code, 200)
        self.assertIn('name="_save"', resposta_comum.content.decode())

    def test_mascara_de_senha_mesmo_com_linhas_anteriores(self):
        """A máscara vale para QUALQUER linha de troca de senha — inclusive
        quando a primeira linha do usuário não é uma criação: as guardas do
        diff de criação não podem engolir a máscara."""
        usuario = User.objects.create_user(
            'senha-y@exemplo.com', 'senha-forte-123',
        )
        # o usuário "existia antes": data de registro aterrada — a primeira
        # linha deixa de ser criação de fato (guarda do diff de criação)
        User.objects.filter(pk=usuario.pk).update(
            date_joined=timezone.now() - timedelta(days=30),
        )
        self.client.force_login(self.superuser)
        self.client.post(
            reverse('admin:auth_user_password_change', args=[usuario.pk]),
            {'password1': 'senha-nova-123', 'password2': 'senha-nova-123'},
        )
        resposta = self.client.get(
            reverse('admin:accounts_user_history', args=[usuario.pk]),
        )

        self.assertEqual(resposta.status_code, 200)
        registros = list(resposta.context['page_obj'].object_list)
        mudancas = list(registros[0].history_delta_changes)
        linha_senha = [c for c in mudancas if c['field'] == 'Senha']
        self.assertEqual(len(linha_senha), 1)
        self.assertEqual(linha_senha[0]['new'], '••••')

    def test_reset_publico_de_senha_grava_motivo_e_mascarada(self):
        """O fluxo público 'esqueci minha senha' define a senha fora do
        admin: sem marcar o motivo, a troca ficaria sem Change reason e a
        máscara não apareceria no Changes."""
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        usuario = User.objects.create_user(
            'reset-x@exemplo.com', 'senha-forte-123',
        )
        uidb64 = urlsafe_base64_encode(force_bytes(usuario.pk))
        token = default_token_generator.make_token(usuario)
        # fluxo real da view moderna: GET no link do e-mail estabelece a
        # sessão e o POST vai para a URL de set-password da sessão
        self.client.get(
            reverse(
                'password_reset_confirm',
                kwargs={'uidb64': uidb64, 'token': token},
            ),
        )
        self.client.post(
            reverse(
                'password_reset_confirm',
                kwargs={'uidb64': uidb64, 'token': 'set-password'},
            ),
            {
                'new_password1': 'senha-do-reset-123',
                'new_password2': 'senha-do-reset-123',
            },
        )
        usuario.refresh_from_db()

        registros = list(usuario.history.order_by('-history_date'))
        motivos = [r.history_change_reason for r in registros]
        self.assertIn('Alterado: Senha', motivos)
        # a máscara é decoração da página do admin (não do ORM): renderizar
        # e asseverar na linha da senha (a mais nova do fluxo é a da
        # verificação de e-mail, não esta)
        self.client.force_login(self.superuser)
        resposta = self.client.get(
            reverse('admin:accounts_user_history', args=[usuario.pk]),
        )
        linha_alvo = next(
            r for r in resposta.context['page_obj'].object_list
            if r.history_change_reason == 'Alterado: Senha'
        )
        linha_senha = [
            c for c in (linha_alvo.history_delta_changes or [])
            if c['field'] == 'Senha'
        ]
        self.assertEqual(len(linha_senha), 1)
        self.assertEqual(linha_senha[0]['new'], '••••')
