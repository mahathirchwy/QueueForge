from alembic import context
from sqlalchemy import create_engine

from queueforge.config import get_settings
from queueforge.models.tables import metadata

url = context.config.attributes.get("url") or get_settings().database_url
if not url:
    raise RuntimeError("Set QUEUEFORGE_DATABASE_URL before running migrations")


def migrate(**options):
    context.configure(target_metadata=metadata, **options)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    migrate(url=url, literal_binds=True)
else:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            migrate(connection=connection)
    finally:
        engine.dispose()
