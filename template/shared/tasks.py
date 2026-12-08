import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone
from django.utils.html import escape

from shared.email_backends import mascarar_urls_appscript
from shared.email_texto import (
    cabecalhos_automaticos,
    com_rodape_automatico,
    html_para_texto,
    mascarar_emails,
)
from shared.models import LogEnvio

logger = logging.getLogger(__name__)


def redirecionar_para_teste(subject, to, rotulo=None):
    """Aplica o redirect de homologação (SEND_TEST_EMAIL_TO) a um disparo.

    Retorna ``(subject, to, headers)``: com a flag ativa, o disparo sai
    para a caixa de teste — o backend segue enviando de verdade e o
    destinatário real fica preservado no X-Original-To (o artefato fica
    DENTRO da mensagem que já saiu do sistema).
    ``rotulo`` — o que identifica o disparo no assunto e no log do worker
    em vez do destinatário: um identificador não sensível evita expor o
    endereço em texto que fica armazenado fora do sistema (assunto da
    caixa de teste, log). Sem rotulo, mantém o comportamento original
    (destinatários no assunto) — é o caso dos disparos de staff.
    Extraída do send_email_task para outros gargalos de envio seguirem o
    mesmo contrato em homologação, sem duplicar o chokepoint.
    """
    if not settings.SEND_TEST_EMAIL_TO:
        return subject, to, None
    originais = ", ".join(to)
    destaque = rotulo or originais
    logger.warning(
        "SEND_TEST_EMAIL_TO ativo: disparo para %s redirecionado para %s",
        destaque,
        settings.SEND_TEST_EMAIL_TO,
    )
    return (
        f"[TESTE → {destaque}] {subject}",
        [settings.SEND_TEST_EMAIL_TO],
        {"X-Original-To": originais},
    )


@shared_task(
    max_retries=5,
    # Falhas transitórias (rede, Google lento, recusa do script) merecem
    # retentativa com backoff; cota diária esgotada falha após as tentativas
    # e fica visível no log do worker.
    autoretry_for=(OSError, RuntimeError),
    retry_backoff=True,
)
def send_email_task(subject, body, to, from_email=None, user_id=None, tipo='', destinatario_id=None, operador_id=None):
    """Envia e-mail pelo backend configurado, fora da requisição HTTP.

    Cadastro e reset enfileiram aqui: o POST não pode segurar o worker da
    web por até EMAIL_TIMEOUT segundos nem falhar porque o Google
    está lento. ``user_id`` — só o cadastro passa — registra no usuário a
    falha final do e-mail de ativação: entre o gate de cota do formulário
    e este task, outra requisição pode consumir a última cota da fila, o
    usuário vê "enviamos" e o link nunca chega. Sem o registro, a conta
    órfã só existiria no log do worker.

    ``destinatario_id`` liga a linha do LogEnvio à CONTA que recebe o
    disparo (decisão 08/12/2026): sem ele, o log não respondia "qual
    envio foi esse?". Quem não passa (ativação) herda ``user_id`` — lá
    destinatário e flag de falha são o mesmo usuário.

    ``operador_id`` liga a linha a QUEM acionou o disparo — hoje só a
    action de boas-vindas tem operador (o superusuário do clique);
    fluxos públicos (ativação, reset) seguem sem, ninguém clicou.

    Com SEND_TEST_EMAIL_TO definida, o disparo sai redirecionado para a
    caixa de teste (ver redirecionar_para_teste).

    O corpo é HTML por contrato (todos os chamadores passam template
    renderizado): sai como multipart/alternative — parte text/plain
    gerada dele, com o rodapé de automação, e o HTML como alternativa
    (ver shared.email_texto; o backend SMTP envia o corpo verbatim como
    text/plain).

    Observabilidade: cada tentativa grava um LogEnvio com o desfecho
    (``tipo`` identifica o disparo — ex.: 'ativacao', 'reset' — sem PII;
    o vínculo com a conta mora no ``destinatario``); a falha PERMANENTE
    dispara alerta imediato para SEND_SUPPORT_EMAIL_TO (ver
    _enviar_alerta_falha) e o digest diário resume as últimas 24h (ver
    digest_diario_envios).
    """
    if destinatario_id is None:
        destinatario_id = user_id
    subject, to, extra_headers = redirecionar_para_teste(subject, to)
    html = com_rodape_automatico(body)
    try:
        mensagem = EmailMultiAlternatives(
            subject,
            html_para_texto(html),
            from_email or settings.DEFAULT_FROM_EMAIL,
            to,
            headers=cabecalhos_automaticos(extra_headers),
        )
        mensagem.attach_alternative(html, 'text/html')
        sent = mensagem.send()
    except (OSError, RuntimeError) as erro:
        if user_id is not None and _retries_exhausted():
            _set_activation_email_failed(user_id, True)
        if _retries_exhausted():
            log = LogEnvio.objects.create(
                tipo=tipo,
                status=LogEnvio.Status.FALHA_PERMANENTE,
                erro=_erro_mascarado(erro),
                destinatario_id=destinatario_id,
                operador_id=operador_id,
            )
            try:
                _enviar_alerta_falha(log)
            except Exception:
                # o alerta não pode mascarar a exceção original do disparo
                logger.exception('alerta de falha de envio não disparou')
        else:
            LogEnvio.objects.create(
                tipo=tipo,
                status=LogEnvio.Status.FALHA_TRANSITORIA,
                erro=_erro_mascarado(erro),
                destinatario_id=destinatario_id,
                operador_id=operador_id,
            )
        raise
    LogEnvio.objects.create(
        tipo=tipo,
        status=LogEnvio.Status.SUCESSO,
        destinatario_id=destinatario_id,
        operador_id=operador_id,
    )
    if user_id is not None:
        _set_activation_email_failed(user_id, False)
    return sent


def _erro_mascarado(erro):
    """Texto do erro sem e-mails (PII) nem URL de Apps Script (credencial),
    truncado."""
    return mascarar_urls_appscript(mascarar_emails(str(erro)))[:500]


def _enviar_para_suporte(assunto, html):
    """Disparo DIRETO para SEND_SUPPORT_EMAIL_TO, fora do chokepoint.

    O alerta e o digest não podem passar pelo send_email_task: um alerta
    que falhasse geraria outro alerta (recursão) e o digest se contaria no
    próprio resumo. O bypass do chokepoint não é bypass do redirect de
    homologação — redirecionar é só reescrita da mensagem, não contagem:
    em homologação, o suporte lê o alerta na caixa de teste. Sem
    destinatário configurado, WARNING — nunca silêncio.
    """
    if not settings.SEND_SUPPORT_EMAIL_TO:
        logger.warning(
            'SEND_SUPPORT_EMAIL_TO vazia: suporte não notificado (%s)', assunto
        )
        return None
    assunto, destinatarios, extra_headers = redirecionar_para_teste(
        assunto, settings.SEND_SUPPORT_EMAIL_TO,
    )
    mensagem = EmailMultiAlternatives(
        assunto,
        html_para_texto(html),
        settings.DEFAULT_FROM_EMAIL,
        destinatarios,
        headers=cabecalhos_automaticos(extra_headers),
    )
    mensagem.attach_alternative(html, 'text/html')
    return mensagem.send()


def _enviar_alerta_falha(log):
    """Alerta imediato de falha PERMANENTE para a caixa de suporte.

    Sem PII: o destinatário do disparo que falhou não aparece — o LogEnvio
    também não o guarda. O operador cruza o tipo com a flag
    activation_email_failed (ou o reset do próprio usuário). O texto do
    erro vem do servidor de e-mail, não é HTML nosso — escapado, nunca
    interpolado cru.
    """
    html = (
        '<p>Falha PERMANENTE de envio de e-mail — retries esgotados.</p>'
        f'<p>Tipo: {escape(log.tipo or "(não informado)")}<br>'
        f'Erro: {escape(log.erro or "(sem detalhe)")}</p>'
        '<p>Detalhes no admin: shared → Logs de envio.</p>'
    )
    _enviar_para_suporte(
        f'[FALHA DE ENVIO] {log.tipo or "e-mail"} — {settings.SITE_NAME}',
        html,
    )


@shared_task
def digest_diario_envios():
    """Resumo diário (beat 08:00 local) das tentativas de envio — 24h.

    Sem atividade na janela, não envia (a caixa de suporte não leva spam
    diário); a própria execução fica registrada no log do worker.
    ``enviado`` reflete o disparo de verdade: sem SEND_SUPPORT_EMAIL_TO,
    False — nunca um sucesso que não aconteceu.
    """
    desde = timezone.now() - timedelta(days=1)
    eventos = LogEnvio.objects.filter(created_at__gte=desde)
    if not eventos.exists():
        logger.info('digest diário de envios: sem atividade nas últimas 24h')
        return {'enviado': False}
    sucessos = eventos.filter(status=LogEnvio.Status.SUCESSO).count()
    transitorias = eventos.filter(status=LogEnvio.Status.FALHA_TRANSITORIA).count()
    permanentes = eventos.filter(status=LogEnvio.Status.FALHA_PERMANENTE).count()
    erros = list(
        eventos.filter(status=LogEnvio.Status.FALHA_PERMANENTE)
        .order_by('-created_at')[:3]
    )
    # o texto do erro vem do servidor de e-mail, não é HTML nosso: escapado
    linhas = ''.join(
        f'<li>{escape(evento.tipo or "e-mail")}: '
        f'{escape(evento.erro or "(sem detalhe)")}</li>'
        for evento in erros
    )
    html = (
        '<p>Resumo dos envios de e-mail das últimas 24h:</p>'
        f'<ul><li>Total: {eventos.count()}</li>'
        f'<li>Sucessos: {sucessos}</li>'
        f'<li>Falhas transitórias: {transitorias}</li>'
        f'<li>Falhas permanentes: {permanentes}</li></ul>'
        + (f'<p>Últimas falhas permanentes:</p><ul>{linhas}</ul>' if erros else '')
        + '<p>Detalhes no admin: shared → Logs de envio.</p>'
    )
    resultado = _enviar_para_suporte(
        f'[Digest de envios] {settings.SITE_NAME}', html,
    )
    return {
        'enviado': bool(resultado),
        'total': eventos.count(),
        'sucessos': sucessos,
        'transitorias': transitorias,
        'permanentes': permanentes,
    }


def _retries_exhausted():
    """True na última tentativa permitida — depois dela não há reenvio."""
    return send_email_task.request.retries >= send_email_task.max_retries


def _set_activation_email_failed(user_id, failed):
    """Acende/apaga o registro de falha; só escreve quando muda.

    Import local: accounts importa shared (tasks), e o caminho de volta
    no topo do módulo criaria ciclo na carga do app.
    """
    from accounts.models import User

    User.objects.filter(pk=user_id, activation_email_failed=not failed).update(
        activation_email_failed=failed
    )
