"""
SQLAlchemy ORM models for WatcherService.

Tables:
  - watchers: stores user-defined monitoring rules
  - alerts:   logs every threshold breach event
"""

import uuid
import datetime
from sqlalchemy import (
    Column, String, Float, Boolean, DateTime, ForeignKey, Text, create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from shared_config import settings

Base = declarative_base()


def generate_uuid() -> str:
    return str(uuid.uuid4())


class Watcher(Base):
    __tablename__ = "watchers"

    id = Column(String, primary_key=True, default=generate_uuid)
    data_source = Column(String, nullable=False)          # e.g. "crypto:BTC", "weather:boulder:wind"
    operator = Column(String, nullable=False)              # "lt", "gt", "lte", "gte", "eq"
    threshold = Column(Float, nullable=False)
    notification_email = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    alerts = relationship("Alert", back_populates="watcher", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Watcher {self.id}: {self.data_source} {self.operator} {self.threshold}>"


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(String, primary_key=True, default=generate_uuid)
    watcher_id = Column(String, ForeignKey("watchers.id"), nullable=False)
    triggered_value = Column(Float, nullable=False)
    message = Column(Text, nullable=True)
    notified = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    watcher = relationship("Watcher", back_populates="alerts")


# ---------- Engine & Session Factory ----------

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def init_db():
    """Create all tables if they don't exist."""
    Base.metadata.create_all(bind=engine)


def get_db():
    """FastAPI dependency that yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
