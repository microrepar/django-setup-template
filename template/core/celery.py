import os

from celery import Celery
from celery.schedules import crontab
from django.conf import settings

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')

app = Celery('core')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()

# Agendamentos em hora LOCAL (settings.TIME_ZONE); requerem o serviço
# `beat` no Compose. `expires` descarta execuções enfileiradas há mais
# que N segundos — depois de uma queda longa do beat, a fila não dispara
# uma rajada de execuções velhas.
app.conf.timezone = settings.TIME_ZONE

app.conf.beat_schedule = {
    # Resumo diário dos envios (observabilidade): às 08:00, cobrindo as
    # últimas 24h — enviados, falhas transitórias e permanentes com os
    # erros mascarados. Sem atividade na janela, não envia (ver
    # shared/tasks.py digest_diario_envios).
    'digest-diario-envios': {
        'task': 'shared.tasks.digest_diario_envios',
        'schedule': crontab(hour=8, minute=0),
        'options': {'expires': 3600},
    },
}
