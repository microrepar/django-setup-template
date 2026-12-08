import os

# Tenta vencer a leitura do .env rodando antes do Django carregar os
# settings. O pytest-django, porém, pode configurar o Django ANTES de
# importar este conftest — por isso o patch do pytest_configure abaixo.
# Fila FICTÍCIA (nada conecta: a suíte roda eager via pytest_configure): o
# settings derruba o startup com broker vazio (fila obrigatória), e os
# reloads de settings dos testes (core/tests/test_settings.py) herdariam
# essa checagem — sem um valor aqui, toda recarga morreria. Hermeticidade
# de brinde: o .env da máquina não vaza para as recargas.
os.environ['CELERY_BROKER_URL'] = 'redis://localhost:6379/0'
# Idem para o ambiente lógico: o .env de produção traz AMBIENTE=PROD
# (correto lá) — sem este pin, o reload de settings nos testes herdaria a
# checagem de cookies Secure da máquina. Os testes injetam o valor que
# querem no os.environ (core/tests/test_settings.py).
os.environ['AMBIENTE'] = ''
# Idem para a caixa de suporte da observabilidade: o .env de produção traz
# SEND_SUPPORT_EMAIL_TO preenchida (correto lá) — sem este pin, o alerta de
# falha e o digest disparariam para a caixa real durante a suíte. Testes do
# modo usam override_settings.
os.environ['SEND_SUPPORT_EMAIL_TO'] = ''


def pytest_configure(config):
    # Testes executam as tarefas Celery eager (inline, sem broker): nada de
    # enfileirar no Redis do Compose — o worker consumiria e dispararia
    # e-mails reais pelo backend configurado no .env.
    from django.conf import settings

    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = True

    # Hermeticidade: o serviço `test` do Compose sobe com env_file: .env — e
    # o .env de um projeto atrás do nginx em produção tem TRUST_PROXY=True
    # (configuração CORRETA nessa topologia). Os testes do get_client_ip e do
    # lockout assumem o default (False): sem este pin, o .env da máquina
    # vaza para a suíte. Testes que precisam de True usam override_settings.
    settings.TRUST_PROXY = False

    # Hermeticidade da flag de homologação: o .env de quem está
    # homologando pode ter SEND_TEST_EMAIL_TO preenchida (correto no
    # ambiente dele) — sem este pin, o redirecionamento vaza para a
    # suíte. Testes do modo usam override_settings.
    settings.SEND_TEST_EMAIL_TO = ''

    # Hermeticidade da caixa de suporte (mesmo racional dos pins acima):
    # sem este patch, o .env da máquina vazaria o destino real para o
    # alerta de falha e o digest durante a suíte.
    settings.SEND_SUPPORT_EMAIL_TO = []

    from core.celery import app

    app.conf.task_always_eager = True
    app.conf.task_eager_propagates = True
