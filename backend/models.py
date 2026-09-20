from sqlalchemy import Column, Integer, BigInteger, String, Float, CheckConstraint, UniqueConstraint
from sqlalchemy.orm import declarative_base

Base = declarative_base()

def BigIntPK():
    """Returns BigInteger column type that degrades to Integer under SQLite for ROWID autoincrement compatibility."""
    return BigInteger().with_variant(Integer, "sqlite")

class User(Base):
    __tablename__ = 'users'
    id = Column(BigIntPK(), primary_key=True, autoincrement=True)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    name = Column(String, nullable=True)
    created_at = Column(String, nullable=True)
    is_active = Column(Integer, default=1)

class ApiKey(Base):
    __tablename__ = 'api_keys'
    user_id = Column(BigInteger, primary_key=True, default=1)
    key_name = Column(String, primary_key=True)
    key_value = Column(String)

class ChatHistory(Base):
    __tablename__ = 'chat_history'
    id = Column(BigIntPK(), primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, nullable=True, index=True, default=1)
    sender = Column(String)
    content = Column(String)
    timestamp = Column(String)
    channel = Column(String)

class CodexAuditLog(Base):
    __tablename__ = 'codex_audit_log'
    id = Column(BigIntPK(), primary_key=True, autoincrement=True)
    timestamp = Column(String)
    tool = Column(String)
    command = Column(String)
    exit_code = Column(Integer)
    detail = Column(String)

class LearnedKnowledge(Base):
    __tablename__ = 'learned_knowledge'
    id = Column(BigIntPK(), primary_key=True, autoincrement=True)
    topic = Column(String, unique=True)
    summary = Column(String)
    detailed_notes = Column(String)
    sources = Column(String)
    timestamp = Column(String)

class GoogleCalendarEvent(Base):
    __tablename__ = 'google_calendar_events'
    id = Column(BigIntPK(), primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, nullable=True, index=True, default=1)
    google_event_id = Column(String, unique=True)
    summary = Column(String)
    description = Column(String)
    start_time = Column(String)
    end_time = Column(String)
    location = Column(String)


