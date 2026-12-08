from typing import ClassVar

from django.contrib.auth.models import AbstractUser, Group
from django.db import models
from django.db.models import F
from simple_history import register
from simple_history.models import HistoricalRecords

from .managers import UserManager


class User(AbstractUser):
    """Usuário autenticado por e-mail (sem username)."""

    username = None
    email = models.EmailField('e-mail', unique=True)
    # Posse do e-mail comprovada pelo link de ativação do cadastro.
    email_verified = models.BooleanField('e-mail verificado', default=False)
    # Incrementado a cada verificação: entra no hash do token de ativação e
    # mata o link usado (uso único). Tokens novos nascem com o valor novo.
    activation_nonce = models.PositiveIntegerField('nonce de ativação', default=0)
    # Aceso quando o e-mail de ativação falha de vez (retries do Celery
    # esgotados — ex.: a cota da fila de envio acabou entre o gate do
    # formulário e o task, corrida que não dá para fechar). A conta existe,
    # mas o link nunca chegou: registro consultável no admin. Apagado
    # quando um reenvio passa.
    activation_email_failed = models.BooleanField('e-mail de ativação não entregue', default=False)
    # Histórico (simple-history): troca de permissão/acesso e composição de
    # grupos (m2m_fields) ficam auditáveis. A senha fica fora do snapshot
    # (o hash mora só na tabela oficial); o login marca skip no receiver
    # próprio (accounts/apps.py) — last_login sozinho não vira histórico.
    history = HistoricalRecords(
        excluded_fields=('password',),
        m2m_fields=('groups',),
    )

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS: ClassVar[list] = ['first_name', 'last_name']

    objects = UserManager()

    def save(self, *args, **kwargs):
        # Unicidade efetiva: e-mails diferem só por caixa não podem coexistir.
        self.email = (self.email or '').lower()
        super().save(*args, **kwargs)

    def ativar_email(self):
        """Confirma a posse do e-mail pelo link: marca a verificação e
        incrementa o nonce, que entra no hash do token — o link usado
        morre e tokens novos nascem com o valor novo (uso único).

        O incremento é atômico na coluna (F): duas verificações
        concorrentes que leram o mesmo nonce não se sobrescrevem (lost
        update — um clique duplo no mesmo link). Feito via queryset e não
        pendurado na instância de propósito: a linha histórica
        (simple-history) captura o estado da instância no save, e uma
        expressão de coluna ali quebraria o INSERT do histórico.
        """
        User.objects.filter(pk=self.pk).update(activation_nonce=F('activation_nonce') + 1)
        self.refresh_from_db(fields=['activation_nonce'])
        self.email_verified = True
        self.save(update_fields=['email_verified', 'activation_nonce'])


# Group é modelo do próprio Django (não recebe campo): o caminho documentado
# do pacote para modelos de terceiros — HistoricalGroup nasce no app
# accounts. O login e o cadastro não tocam Group: histórico puro.
register(Group, app='accounts')
