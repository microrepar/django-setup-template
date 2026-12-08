"""Modelos abstratos compartilhados.

Modelo novo do projeto herda de BaseModel — nunca de models.Model direto:
id UUID, created_at/updated_at e o helper update() vêm prontos. O User é a
única exceção (AbstractUser, para o auth do Django). O contrato é imposto
pelo teste shared/tests/test_models.py.
"""

from uuid import uuid4

from django.conf import settings
from django.db import models


class TimeStampedModel(models.Model):
    """Modelo abstrato com timestamp de criação/atualização."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class UUIDModel(models.Model):
    """Modelo abstrato com chave primária UUID4."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)

    class Meta:
        abstract = True


class ActiveModel(models.Model):
    """Modelo abstrato com flag de ativação."""

    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True


class BaseModel(TimeStampedModel, UUIDModel):
    """Modelo abstrato herdado por todos os modelos do projeto, exceto o User."""

    class Meta:
        # Subclasse de modelo abstrato não é abstrata por herança: sem isto,
        # o Django criaria uma tabela para o próprio BaseModel.
        abstract = True

    def update(self, commit=True, **kwargs):
        """Altera campos e persiste em uma chamada — parte do contrato que
        todo modelo do projeto recebe pronto (pk UUID, timestamps, update()),
        imposto pelo teste shared/tests/test_models.py."""
        for key, value in kwargs.items():
            setattr(self, key, value)
        if commit:
            self.save()


class LogEnvio(BaseModel):
    """Tentativa de envio registrada no chokepoint (shared/tasks.py).

    Observabilidade do e-mail: cada disparo grava o desfecho — a falha
    permanente dispara alerta imediato para SEND_SUPPORT_EMAIL_TO e o
    digest diário (beat 08:00) resume as últimas 24h. PII: o endereço do
    destinatário NÃO mora aqui (segue na ficha da conta) — a linha
    carrega o VÍNCULO com a conta (decisão 08/12/2026: sem ele, o log não
    respondia "qual envio foi esse?", nem na falha nem no sucesso) e,
    quando o disparo tem autor (action do admin), o vínculo com o
    OPERADOR — "quem acionou?" é pergunta de auditoria; o texto de erro é
    mascarado (URLs do Apps Script e e-mails) e truncado antes de gravar.
    """

    class Status(models.TextChoices):
        SUCESSO = 'SUCESSO', 'Sucesso'
        FALHA_TRANSITORIA = 'FALHA_TRANSITORIA', 'Falha transitória'
        FALHA_PERMANENTE = 'FALHA_PERMANENTE', 'Falha permanente'

    # O que identifica o disparo (ex.: 'ativacao', 'reset') — sem PII.
    tipo = models.CharField('tipo de disparo', max_length=50, blank=True)
    status = models.CharField('status', max_length=20, choices=Status.choices)
    erro = models.TextField('erro mascarado', blank=True)
    # A CONTA que recebeu o disparo (ativação, reset, boas-vindas). O log
    # é auditoria: a conta não leva o log junto se for apagada (SET_NULL
    # — a linha sobrevive com o desfecho, mesmo sem a ficha).
    destinatario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='destinatário',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='logs_envio',
    )
    # QUEM acionou o disparo: hoje só a action de boas-vindas tem
    # operador (o superusuário do clique); fluxos públicos (ativação,
    # reset) nascem sem — ninguém clicou. Mesmo desenho do destinatário:
    # FK sem PII embutida, o endereço mora na ficha da conta.
    operador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='operador',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='logs_envio_como_operador',
    )

    class Meta:
        verbose_name = 'log de envio'
        verbose_name_plural = 'logs de envio'
        ordering = ['-created_at']
