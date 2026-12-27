from alembic import context

from backend.database import Base, Database
from backend.settings import Settings

db = Database(context.config.attributes.get("database_url") or Settings().database_url)
with db.engine.connect() as con:
    context.configure(connection=con, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
db.engine.dispose()
