"""Cobertura do HealthView — o único endpoint público de diagnóstico.

Sem teste, o health mente em silêncio: responde "ok" com o banco morto (ou
explode com o banco vivo) e o orquestrador fica cego — ele reinicia/desvia
o serviço com base NESTA resposta. Os dois ramos são o contrato: 200/ok
com banco respondendo, 500/error com banco fora. B2 do review de novembro
foi ACEITO CONSCIENTEMENTE (health público é o padrão de orquestrador/balanceador,
sem credencial; abuso contido pelo limit_req do nginx; SELECT 1 é proposital
— health que não consulta o banco não detecta o banco morto) — ver
.docs/CODE-REVIEW-2026-11.md.
"""

from unittest import mock

from django.db import Error
from django.test import TestCase
from django.urls import reverse


class HealthViewTestCase(TestCase):
    def test_banco_vivo_responde_ok(self):
        response = self.client.get(reverse('health'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})

    def test_banco_morto_responde_500_e_error(self):
        # o ramo que importa: com o banco fora, a resposta TEM que ser
        # 500/error — "ok" aqui enganaria o orquestrador (health que mente
        # = serviço reiniciando na base de uma resposta falsa)
        with mock.patch(
            'shared.views.connection.cursor', side_effect=Error('banco fora')
        ):
            response = self.client.get(reverse('health'))

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {'status': 'error'})

    def test_eh_um_endpoint_publico_sem_autenticacao(self):
        # B2 aceito conscientemente: orquestrador/balanceador chamam SEM
        # credencial — este teste fixa a decisão (virar 401/302 seria
        # regressão do contrato com o orquestrador, não correção)
        response = self.client.get(reverse('health'))

        self.assertEqual(response.status_code, 200)
