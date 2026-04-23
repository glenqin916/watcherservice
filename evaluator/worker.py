"""
WatcherService — Rule Evaluation Worker

Continuously reads active watcher rules from PostgreSQL, performs threshold
comparisons against cached values in Redis, and publishes notification jobs
to RabbitMQ when a threshold is breached.

Cooldown logic: once a rule triggers, it will not fire again for the same
watcher until COOLDOWN_SECONDS have elapsed (tracked via Redis keys).
"""

import sys
import os
import time
import json
import logging
import uuid
import datetime

import redis
import pika
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from shared_config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] evaluator: %(message)s")
logger = logging.getLogger("evaluator")

# ---------- Infra clients ----------

engine = create_engine(settings.database_url, pool_pre_ping=True)
Session = sessionmaker(bind=engine)

redis_client = redis.Redis(
    host=settings.redis_host,
    port=settings.redis_port,
    decode_responses=True,
)

COOLDOWN_SECONDS = 300  # 5-minute cooldown between repeated alerts


# ---------- Comparison operators ----------

OPERATORS = {
    "lt":  lambda val, thresh: val < thresh,
    "gt":  lambda val, thresh: val > thresh,
    "lte": lambda val, thresh: val <= thresh,
    "gte": lambda val, thresh: val >= thresh,
    "eq":  lambda val, thresh: val == thresh,
}


def get_rabbitmq_channel():
    """Open a RabbitMQ connection and declare the notification queue."""
    params = pika.ConnectionParameters(
        host=settings.rabbitmq_host,
        port=settings.rabbitmq_port,
        credentials=pika.PlainCredentials(settings.rabbitmq_user, settings.rabbitmq_password),
        heartbeat=600,
        blocked_connection_timeout=300,
    )
    connection = pika.BlockingConnection(params)
    channel = connection.channel()
    channel.queue_declare(queue=settings.rabbitmq_queue, durable=True)
    return connection, channel


def evaluate_once(channel):
    """Single evaluation cycle."""
    session = Session()
    try:
        rows = session.execute(text(
            "SELECT id, data_source, operator, threshold, notification_email "
            "FROM watchers WHERE is_active = true"
        )).fetchall()
    except Exception as exc:
        logger.warning("Could not read watchers: %s", exc)
        return
    finally:
        session.close()

    if not rows:
        logger.debug("No active watchers.")
        return

    breaches = 0
    for watcher_id, data_source, operator, threshold, email in rows:
        # Read latest cached value from Redis
        raw = redis_client.get(data_source)
        if raw is None:
            continue  # data not yet polled

        try:
            cached = json.loads(raw)
            current_value = float(cached["value"])
        except (json.JSONDecodeError, KeyError, ValueError):
            logger.warning("Bad Redis value for %s: %s", data_source, raw)
            continue

        # Evaluate threshold
        compare_fn = OPERATORS.get(operator)
        if compare_fn is None:
            logger.warning("Unknown operator '%s' on watcher %s", operator, watcher_id)
            continue

        if not compare_fn(current_value, threshold):
            continue  # threshold NOT breached

        # Cooldown check
        cooldown_key = f"cooldown:{watcher_id}"
        if redis_client.get(cooldown_key):
            continue  # recently notified, skip
        redis_client.setex(cooldown_key, COOLDOWN_SECONDS, "1")

        # Record alert in PostgreSQL
        alert_id = str(uuid.uuid4())
        message = (
            f"[WatcherService] {data_source} is {current_value} "
            f"(threshold: {operator} {threshold})"
        )
        session2 = Session()
        try:
            session2.execute(text(
                "INSERT INTO alerts (id, watcher_id, triggered_value, message, notified, created_at) "
                "VALUES (:id, :wid, :val, :msg, false, :ts)"
            ), {
                "id": alert_id,
                "wid": watcher_id,
                "val": current_value,
                "msg": message,
                "ts": datetime.datetime.utcnow(),
            })
            session2.commit()
        except Exception as exc:
            logger.error("Failed to insert alert: %s", exc)
            session2.rollback()
        finally:
            session2.close()

        # Publish notification job to RabbitMQ
        job = {
            "alert_id": alert_id,
            "watcher_id": watcher_id,
            "email": email,
            "data_source": data_source,
            "current_value": current_value,
            "operator": operator,
            "threshold": threshold,
            "message": message,
        }
        channel.basic_publish(
            exchange="",
            routing_key=settings.rabbitmq_queue,
            body=json.dumps(job),
            properties=pika.BasicProperties(delivery_mode=2),  # persistent
        )
        breaches += 1
        logger.info("BREACH  watcher=%s  %s=%s  %s %s → queued alert %s",
                     watcher_id, data_source, current_value, operator, threshold, alert_id)

    if breaches:
        logger.info("Evaluation cycle: %d breaches out of %d rules", breaches, len(rows))


def main():
    logger.info("Evaluator starting — interval %ds", settings.eval_interval)

    connection, channel = get_rabbitmq_channel()

    while True:
        try:
            evaluate_once(channel)
        except pika.exceptions.AMQPConnectionError:
            logger.warning("RabbitMQ connection lost — reconnecting …")
            connection, channel = get_rabbitmq_channel()
        except Exception as exc:
            logger.exception("Evaluation cycle failed: %s", exc)
        time.sleep(settings.eval_interval)


if __name__ == "__main__":
    main()
