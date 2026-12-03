from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase

from accounts.models import HistoricalUser_groups

User = get_user_model()


class LimparHistoricoTestCase(TestCase):
    """O comando change_history apaga as LINHAS do histórico (todas as
    tabelas Historical* geradas pelo simple-history, incluindo a M2M de
    grupos) e preserva os registros vivos. Sem --remove é inventário:
    nada é apagado."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user(
            'curador@exemplo.com', 'senha-forte-123',
        )
        cls.usuario.first_name = 'Curador'
        cls.usuario.save()  # 2 linhas de histórico do usuário
        cls.grupo = Group.objects.create(name='Curadoria')
        cls.usuario.groups.set([cls.grupo])  # + linhas user_groups

    def test_inventario_sem_remove_nada_deleta(self):
        antes_usuario = User.history.count()
        antes_grupos = HistoricalUser_groups.objects.count()
        saida = StringIO()
        call_command('change_history', stdout=saida)

        self.assertEqual(User.history.count(), antes_usuario)
        self.assertEqual(HistoricalUser_groups.objects.count(), antes_grupos)
        self.assertIn('nada foi apagado', saida.getvalue())

    def test_remove_limpa_historico_e_preserva_registros_vivos(self):
        call_command('change_history', '--remove', stdout=StringIO())

        # histórico zerado, em TODAS as tabelas geradas
        self.assertEqual(User.history.count(), 0)
        self.assertEqual(Group.history.count(), 0)
        self.assertEqual(HistoricalUser_groups.objects.count(), 0)
        # registros vivos intactos
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(User.objects.get(pk=self.usuario.pk).first_name, 'Curador')
        self.assertEqual(Group.objects.count(), 1)
