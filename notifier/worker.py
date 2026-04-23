"""
WatcherService — Notification Worker

Consumes alert jobs from the RabbitMQ queue and sends notification emails
via the SendGrid API.  Failed sends are NACKed and requeued for retry.
"""

import sys
import os
import json
import logging
import time

import pika
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from shared_config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] notifier: %(message)s")
logger = logging.getLogger("notifier")

engine = create_engine(settings.database_url, pool_pre_ping=True)
Session = sessionmaker(bind=engine)


def send_email(to_email: str, subject: str, body: str) -> bool:
    """Send an email via SendGrid.  Returns True on success."""
    if not settings.sendgrid_api_key:
        logger.warning("SENDGRID_API_KEY not set — printing email to log instead.")
        logger.info("TO: %s | SUBJECT: %s | BODY: %s", to_email, subject, body)
        return True  # treat as success in dev mode

    message = Mail(
        from_email=settings.sendgrid_from_email,
        to_emails=to_email,
        subject=subject,
        plain_text_content=body,
    )
    try:
        sg = SendGridAPIClient(settings.sendgrid_api_key)
        response = sg.send(message)
        logger.info("SendGrid response: %s", response.status_code)
        return 200 <= response.status_code < 300
    except Exception as exc:
        logger.error("SendGrid send failed: %s", exc)
        return False


def mark_alert_notified(alert_id: str):
    """Update the alert row so notified = True."""
    session = Session()
    try:
        session.execute(
            text("UPDATE alerts SET notified = true WHERE id = :aid"),
            {"aid": alert_id},
        )
        session.commit()
    except Exception as exc:
        logger.error("Could not mark alert %s as notified: %s", alert_id, exc)
        session.rollback()
    finally:
        session.close()


def on_message(channel, method, properties, body):
    """Callback invoked for each queued notification job."""
    try:
        job = json.loads(body)
    except json.JSONDecodeError:
        logger.error("Invalid JSON in queue message — discarding.")
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return

    alert_id = job.get("alert_id", "unknown")
    email = job.get("email")
    data_source = job.get("data_source", "")
    current_value = job.get("current_value", "")
    operator = job.get("operator", "")
    threshold = job.get("threshold", "")
    message = job.get("message", "")

    subject = f"WatcherService Alert: {data_source}"
    body_text = (
        f"Your watcher rule has been triggered.\n\n"
        f"Data Source : {data_source}\n"
        f"Condition   : {operator} {threshold}\n"
        f"Current     : {current_value}\n\n"
        f"{message}\n\n"
        f"— WatcherService"
    )

    success = send_email(email, subject, body_text)
    if success:
        channel.basic_ack(delivery_tag=method.delivery_tag)
        mark_alert_notified(alert_id)
        logger.info("Notified %s for alert %s", email, alert_id)
    else:
        # Requeue for retry
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
        logger.warning("Failed to notify %s — requeued alert %s", email, alert_id)


def main():
    logger.info("Notification worker starting …")

    while True:
        try:
            params = pika.ConnectionParameters(
                host=settings.rabbitmq_host,
                port=settings.rabbitmq_port,
                credentials=pika.PlainCredentials(
                    settings.rabbitmq_user, settings.rabbitmq_password
                ),
                heartbeat=600,
                blocked_connection_timeout=300,
            )
            connection = pika.BlockingConnection(params)
            channel = connection.channel()
            channel.queue_declare(queue=settings.rabbitmq_queue, durable=True)
            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(queue=settings.rabbitmq_queue, on_message_callback=on_message)

            logger.info("Waiting for notification jobs on queue '%s' …", settings.rabbitmq_queue)
            channel.start_consuming()
        except pika.exceptions.AMQPConnectionError:
            logger.warning("RabbitMQ not ready — retrying in 5s …")
            time.sleep(5)
        except KeyboardInterrupt:
            logger.info("Shutting down.")
            break
        except Exception as exc:
            logger.exception("Unexpected error: %s — restarting consumer in 5s", exc)
            time.sleep(5)


if __name__ == "__main__":
    main()
