"""Formatação do corpo dos e-mails automáticos.

O backend SMTP (django.core.mail.backends.smtp) envia o corpo da mensagem
verbatim como text/plain — e todo corpo deste projeto é HTML. Sem
alternativa HTML anexada, o cliente do destinatário renderiza o fonte cru
(bug observado na primeira homologação SMTP de um projeto gerado). Este
módulo concentra a composição: converte o HTML para a parte text/plain,
injeta o rodapé padrão de e-mail automático e produz os cabeçalhos que
sinalizam geração automática (RFC 3834 e o equivalente Microsoft), para
auto-respostas não desafiarem o remetente.

O contrato do body é explícito: HTML — é o que o backend Apps Script já
tratava como htmlBody (ver .docs/apps_script_email.gs) e o que todos os
chamadores passam hoje.
"""

import re
from html.parser import HTMLParser

# Blocos que abrem linha nova na conversão; fim de célula vira espaço
# para montar as linhas "Rótulo: valor" das tabelas dos templates.
_BLOCOS = frozenset({
    'address', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'ol',
    'p', 'table', 'tr', 'ul', 'hr',
})

# PII: o destinatário é a informação sensível que exceções de envio
# carregam no próprio texto — SMTPRecipientsRefused traz quem o servidor
# recusou (ex.: {'joao@exemplo.com': (550, b'user unknown')}), e esse
# texto vai para LogEnvio.erro e para o alerta/digest. Sem máscara, o
# funil de observabilidade vira o vazamento.
_EMAIL_NO_TEXTO = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')

RODAPE_AUTOMATICO_HTML = (
    '<div style="margin:16px 0 0;padding:12px;font-size:12px;'
    'color:#888888;text-align:center;">'
    'Este é um e-mail enviado automaticamente. Por favor, não responda.'
    '</div>'
)

# RFC 3834 (Auto-Submitted) + X-Auto-Response-Suppress (Exchange/Outlook):
# vacation replies e desafios de antispam não devem responder a um envio
# automático.
CABECALHOS_AUTOMATICO = {
    'Auto-Submitted': 'auto-generated',
    'X-Auto-Response-Suppress': 'OON, DR, RN, NRN, AutoReply',
}


class _ConversorTexto(HTMLParser):
    """Acumula tokens (texto, '\n' de bloco, ' ' de célula) e resolve as
    âncoras no fechamento — o href precisa do texto interno para decidir
    entre "texto (url)" e a URL crua."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._partes = []
        self._href = None
        self._texto_anchor = []

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            self._partes.append('\n')
        elif tag == 'a':
            self._href = dict(attrs).get('href')
            self._texto_anchor = []

    def handle_startendtag(self, tag, attrs):
        if tag == 'br':
            self._partes.append('\n')

    def handle_endtag(self, tag):
        if tag == 'a':
            href, self._href = self._href, None
            texto = ''.join(self._texto_anchor).strip()
            self._texto_anchor = []
            if not texto:
                return
            if href and href != texto and href.startswith(('http://', 'https://')):
                self._partes.append(f'{texto} ({href})')
            else:
                self._partes.append(texto)
        elif tag in ('td', 'th'):
            self._partes.append(' ')
        elif tag in _BLOCOS:
            self._partes.append('\n')

    def handle_data(self, data):
        if self._href is not None:
            self._texto_anchor.append(data)
        else:
            self._partes.append(data)

    def texto(self):
        linhas = [linha.strip() for linha in ''.join(self._partes).split('\n')]
        saida = []
        for linha in linhas:
            if linha or not saida or saida[-1]:
                saida.append(linha)
        return '\n'.join(saida).strip()


def html_para_texto(html):
    """Versão text/plain de um corpo HTML, preservando links e rótulos.

    Regras: <br> e fim de bloco viram quebra de linha; fim de célula vira
    espaço (linhas "Rótulo: valor"); âncora http(s) vira "texto (url)" —
    salvo quando o texto já é a própria URL (rodapé "copie e cole" dos
    templates), que sai sem duplicar; entidades são decodificadas e
    linhas em branco consecutivas colapsam em uma.
    """
    conversor = _ConversorTexto()
    conversor.feed(html)
    conversor.close()
    return conversor.texto()


def com_rodape_automatico(html):
    """Injeta o rodapé padrão antes do </body> (ou no fim, se ausente).

    Centralizado no gargalo do envio em vez de copiado nos templates: um
    único texto para manter — o rodapé entra até em template novo que
    esqueça de incluí-lo.
    """
    if '</body>' in html:
        return html.replace('</body>', RODAPE_AUTOMATICO_HTML + '</body>', 1)
    return html + RODAPE_AUTOMATICO_HTML


def cabecalhos_automaticos(extra=None):
    """Cabeçalhos de automação mesclados com os extras do disparo.

    Extras (o X-Original-To do redirect de homologação) coexistem com os
    padrões e vencem em conflito — quem dispara sabe mais que o default.
    """
    return {**CABECALHOS_AUTOMATICO, **(extra or {})}


def mascarar_email(email):
    """Mascara o local do endereço: ``jo***@exemplo.com``.

    Local de até 2 caracteres sai inteiro em asteriscos — revelar 2 de 2
    seria revelar tudo; a partir de 3, os 2 primeiros identificam a caixa
    para o operador (cruzar com o que ele já sabe) sem entregar o resto.
    """
    local, _, dominio = email.partition('@')
    if len(local) <= 2:
        return f'***@{dominio}'
    return f'{local[:2]}***@{dominio}'


def mascarar_emails(texto):
    """Mascara todo endereço de e-mail embutido em um texto (ex.: erro).

    O LogEnvio promete que destinatários nunca entram no registro: o
    texto da exceção de envio passa por aqui antes de gravar.
    """
    return _EMAIL_NO_TEXTO.sub(
        lambda achado: mascarar_email(achado.group(0)), texto,
    )
