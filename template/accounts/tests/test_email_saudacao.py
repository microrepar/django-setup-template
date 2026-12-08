"""Saudação dos e-mails automáticos: usa o nome que a conta TEM.

O contrato (critério do usuário, 08/12/2026 — em ordem):
1. first_name + last_name → "Olá, Ana Souza," (nome COMPLETO)
2. só first_name           → "Olá, Ana,"
3. só last_name            → "Olá, Souza,"
4. nenhum                  → "Olá!" limpo, sem vírgula

Antes, o template gravava "Olá, {{ first_name }}," e a conta sem nome
exibia "Olá, ," — vírgula perdida sobre nada.
"""

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import SimpleTestCase

User = get_user_model()

# Contexto mínimo que cada template precisa além do user (os {% url %} e
# os textos referenciam estes valores).
TEMPLATES = (
    (
        'registration/activation_email.html',
        {'protocol': 'http', 'domain': 'testserver', 'uid': 'uid', 'token': 'token'},
    ),
    (
        'registration/boas_vindas_email.html',
        {'site_name': 'Sistema Teste', 'site_url': 'http://testserver', 'uid': 'uid', 'token': 'token'},
    ),
)


class SaudacaoDosEmailsTestCase(SimpleTestCase):
    """Instâncias NÃO salvas: o template só lê atributos, sem banco."""

    def _render(self, template, base, **campos):
        user = User(email='pessoa@exemplo.com', **campos)
        return render_to_string(template, {**base, 'user': user})

    def test_somente_first_name(self):
        for template, base in TEMPLATES:
            with self.subTest(template=template):
                corpo = self._render(template, base, first_name='Ana')

                self.assertIn('Olá, Ana,', corpo)

    def test_somente_last_name(self):
        # a conta só com sobrenome não pode saudar com vírgula sobre nada
        for template, base in TEMPLATES:
            with self.subTest(template=template):
                corpo = self._render(template, base, last_name='Souza')

                self.assertIn('Olá, Souza,', corpo)
                self.assertNotIn('Olá, ,', corpo)

    def test_ambos_os_nomes_usa_o_nome_completo(self):
        # critério 1, em ordem: com os dois nomes na conta, a saudação é
        # o nome COMPLETO — não o primeiro sozinho
        for template, base in TEMPLATES:
            with self.subTest(template=template):
                corpo = self._render(
                    template, base, first_name='Ana', last_name='Souza',
                )

                self.assertIn('Olá, Ana Souza,', corpo)
                # o primeiro nome sozinho não pode aparecer como saudação
                self.assertNotIn('Olá, Ana,', corpo)

    def test_sem_nome_nenhum(self):
        # sem nome na conta, a saudação fecha limpa: "Olá!" — sem a
        # vírgula perdida "Olá, ,"
        for template, base in TEMPLATES:
            with self.subTest(template=template):
                corpo = self._render(template, base)

                self.assertIn('Olá!', corpo)
                self.assertNotIn('Olá,', corpo)
                self.assertNotIn('Olá, ,', corpo)
