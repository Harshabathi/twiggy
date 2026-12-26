from sqlalchemy import create_engine, make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

_url = make_url(settings.database_url)
# SQLAlchemy 2.1 maps a plain postgresql:// to psycopg 3; we install psycopg2.
if _url.drivername == "postgresql":
    _url = _url.set(drivername="postgresql+psycopg2")
_args = {"check_same_thread": False} if _url.drivername.startswith("sqlite") else {}
# pre_ping: a hosted Postgres may drop idle connections.
engine = create_engine(_url, connect_args=_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

