"""Unidade do shared/email_texto: conversão html→texto do corpo, rodapé
de automação e cabeçalhos anti-auto-resposta.

Cada caso codifica uma regra do contrato dos e-mails automáticos: o texto
precisa preservar links e rótulos (clientes sem HTML ainda entregam o
conteúdo), a URL não pode aparecer duplicada e todo disparo avisa que não
deve ser respondido.
"""

from django.test import TestCase

from shared.email_texto import (
    RODAPE_AUTOMATICO_HTML,
    cabecalhos_automaticos,
    com_rodape_automatico,
    html_para_texto,
)


class HtmlParaTextoTestCase(TestCase):
    """O texto gerado precisa ser fiel: linhas, rótulos, links, acentos."""

    def test_blocos_e_br_viram_linhas(self):
        html = '<p>Um</p><p>Dois<br>Tres</p>'
        self.assertEqual(html_para_texto(html), 'Um\nDois\nTres')

    def test_tabela_td_vira_linha_rotulo_valor(self):
        html = (
            '<table><tr>'
            '<td><strong style="color:#123">Categoria:</strong></td>'
            '<td>Reclamação USF/PSF</td>'
            '</tr></table>'
        )
        self.assertIn('Categoria: Reclamação USF/PSF', html_para_texto(html))

    def test_anchor_distinta_ganha_url_entre_parenteses(self):
        html = '<a href="http://x.test/pesquisa/1/">Responder</a>'
        self.assertEqual(
            html_para_texto(html),
            'Responder (http://x.test/pesquisa/1/)',
        )

    def test_anchor_cujo_texto_ja_e_a_url_nao_duplica(self):
        html = '<a href="http://x.test/p/">http://x.test/p/</a>'
        self.assertEqual(html_para_texto(html), 'http://x.test/p/')

    def test_acentos_e_entidades_preservados(self):
        html = '<p>Relação &amp; ação — título</p>'
        self.assertEqual(html_para_texto(html), 'Relação & ação — título')

    def test_colapsa_linhas_em_branco_consecutivas(self):
        html = '<p>A</p>\n\n\n    <p>B</p>'
        self.assertEqual(html_para_texto(html), 'A\n\nB')

    def test_tags_sem_regra_sao_removidas_com_o_texto_mantido(self):
        html = '<span style="color:#333">ok</span><img src="x.png" alt="">!'
        self.assertEqual(html_para_texto(html), 'ok!')


class RodapeAutomaticoTestCase(TestCase):
    """Todo e-mail automático termina avisando que não deve ser respondido."""

    def test_rodape_entrar_antes_do_fechamento_do_body(self):
        html = '<html><body><p>Corpo</p></body></html>'
        resultado = com_rodape_automatico(html)
        self.assertIn(RODAPE_AUTOMATICO_HTML, resultado)
        self.assertLess(
            resultado.index(RODAPE_AUTOMATICO_HTML), resultado.index('</body>')
        )

    def test_rodape_sem_body_vai_no_fim(self):
        html = '<p>Corpo</p>'
        resultado = com_rodape_automatico(html)
        self.assertTrue(resultado.endswith(RODAPE_AUTOMATICO_HTML))

    def test_rodape_avisa_que_e_automatico_e_nao_responder(self):
        self.assertIn('automaticamente', RODAPE_AUTOMATICO_HTML)
        self.assertIn('não responda', RODAPE_AUTOMATICO_HTML.lower())


class CabecalhosAutomaticosTestCase(TestCase):
    """RFC 3834 + equivalente Microsoft: sinalizar geração automática para
    auto-respostas (vacation, challanges) não desafiarem o remetente."""

    def test_padrao_marca_geracao_automatica(self):
        cabecalhos = cabecalhos_automaticos()
        self.assertEqual(cabecalhos['Auto-Submitted'], 'auto-generated')
        self.assertIn('AutoReply', cabecalhos['X-Auto-Response-Suppress'])

    def test_extras_sobrepõem_e_coexistem_com_os_padrao(self):
        cabecalhos = cabecalhos_automaticos({'X-Original-To': 'a@b.test'})
        self.assertEqual(cabecalhos['X-Original-To'], 'a@b.test')
        self.assertEqual(cabecalhos['Auto-Submitted'], 'auto-generated')

    def test_extra_com_chave_do_padrao_vence(self):
        cabecalhos = cabecalhos_automaticos({'Auto-Submitted': 'auto-replied'})
        self.assertEqual(cabecalhos['Auto-Submitted'], 'auto-replied')
