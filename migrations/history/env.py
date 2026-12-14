"""Migrations du service historique (base loyerlens_history) : `alembic -n history upgrade head`."""
from alembic import context

from loyer.services.history import DATABASE_URL, Base
from loyer.services.common import ensure_database, make_engine

ensure_database(DATABASE_URL)
with make_engine(DATABASE_URL).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
