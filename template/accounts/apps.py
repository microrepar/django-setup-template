from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'

    def ready(self):
        # O login do Django atualiza last_login (receiver nativo
        # update_last_login) e, com o simple-history no User, criaria um
        # registro de histórico POR LOGIN — ruído sem valor de auditoria.
        # O substituto mantém o comportamento (last_login em dia) e marca o
        # skip documentado do pacote: last_login sozinho não vira histórico;
        # qualquer mudança real continua registrando. Executa depois do
        # ready() do auth (ordem do INSTALLED_APPS), por isso o disconnect
        # do nativo funciona.
        from django.contrib.auth import signals as auth_signals
        from django.contrib.auth.signals import user_logged_in
        from django.utils import timezone

        auth_signals.user_logged_in.disconnect(
            dispatch_uid='update_last_login',
        )

        def atualizar_ultimo_login_sem_historico(sender, user, **kwargs):
            user.last_login = timezone.now()
            user.skip_history_when_saving = True
            user.save(update_fields=['last_login'])

        user_logged_in.connect(
            atualizar_ultimo_login_sem_historico,
            dispatch_uid='accounts-update-last-login-sem-historico',
        )
