from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import Base

Session = sessionmaker(expire_on_commit=False)


def init_db(url: str | None = None) -> None:
    url = url or settings.db_url
    if url.startswith("sqlite"):
        options = {"connect_args": {"timeout": 15}}
    else:
        # Hosted databases often sit behind a pooler, which breaks prepared statements.
        options = {"pool_recycle": 300, "connect_args": {"prepare_threshold": None, "connect_timeout": 10}}
    engine = create_engine(url, pool_pre_ping=True, **options)
    Session.configure(bind=engine)
    Base.metadata.create_all(engine)
