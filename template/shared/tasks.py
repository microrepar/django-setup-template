import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives

from shared.email_texto import (
    cabecalhos_automaticos,
    com_rodape_automatico,
    html_para_texto,
)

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
def send_email_task(subject, body, to, from_email=None, user_id=None):
    """Envia e-mail pelo backend configurado, fora da requisição HTTP.

    Cadastro e reset enfileiram aqui: o POST não pode segurar o worker da
    web por até EMAIL_TIMEOUT segundos nem falhar porque o Google
    está lento. ``user_id`` — só o cadastro passa — registra no usuário a
    falha final do e-mail de ativação: entre o gate de cota do formulário
    e este task, outra requisição pode consumir a última cota da fila, o
    usuário vê "enviamos" e o link nunca chega. Sem o registro, a conta
    órfã só existiria no log do worker.

    Com SEND_TEST_EMAIL_TO definida, o disparo sai redirecionado para a
    caixa de teste (ver redirecionar_para_teste).

    O corpo é HTML por contrato (todos os chamadores passam template
    renderizado): sai como multipart/alternative — parte text/plain
    gerada dele, com o rodapé de automação, e o HTML como alternativa
    (ver shared.email_texto; o backend SMTP envia o corpo verbatim como
    text/plain).
    """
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
    except (OSError, RuntimeError):
        if user_id is not None and _retries_exhausted():
            _set_activation_email_failed(user_id, True)
        raise
    if user_id is not None:
        _set_activation_email_failed(user_id, False)
    return sent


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
