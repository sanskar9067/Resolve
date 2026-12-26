"""Celery transports opaque job IDs only. Redis DB 1 isolates the broker."""

import os

from celery import Celery

url = os.getenv("AI_BROKER_URL", "redis://localhost:6379/1")
app = Celery("resolve", broker=url, include=["assistant.worker"])
app.conf.update(
    task_default_queue="inference",
    accept_content=["json"],
    task_serializer="json",
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_send_task_events=True,
    task_send_sent_event=True,
    worker_cancel_long_running_tasks_on_connection_loss=True,
    broker_transport_options={
        "visibility_timeout": 210,
        "socket_connect_timeout": 3,
        "socket_timeout": 5,
    },
    task_publish_retry=False,
)
