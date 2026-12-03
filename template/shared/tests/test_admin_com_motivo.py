from django.contrib import admin as dj_admin
from django.test import TestCase
from simple_history.models import registered_models

from shared.admin import AdminComMotivoDeMudanca


class TodoModeloRastreadoTemAcabamentoTestCase(TestCase):
    """Todo modelo rastreado pelo simple-history tem, no seu admin, o
    acabamento do projeto (AdminComMotivoDeMudanca): motivo automático,
    estado inicial retroativo rotulado ('Estado inicial (registrado na
    primeira edição)') e None exibido literalmente. Rastrear sem o
    acabamento gera histórico sem rótulo e sem estado inicial — a regra
    'rastreado = acabado' é de cobertura, não por caso."""

    def test_todo_modelo_rastreado_tem_o_acabamento(self):
        # registered_models contém também o through do M2M (User_groups),
        # que não tem manager de histórico
        rastreados = {
            modelo for modelo in registered_models.values()
            if hasattr(modelo, 'history')
        }
        violacoes = sorted(
            modelo.__name__
            for modelo in rastreados
            if not isinstance(
                dj_admin.site._registry.get(modelo),
                AdminComMotivoDeMudanca,
            )
        )
        self.assertEqual(violacoes, [])
