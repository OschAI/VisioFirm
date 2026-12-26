"""Persistence: the engine, the schema and the repositories.

No other package runs a statement: the services hand a ``Connection`` on, from what opens a transaction
to what stores something in it. ``DatabaseError`` is whatever a statement can fail with.
"""

from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError as DatabaseError

from visiofirm.db.engine import connection, dispose, get_engine, transaction
from visiofirm.db.schema import migrate

__all__ = ["Connection", "DatabaseError", "connection", "dispose", "get_engine", "migrate", "transaction"]
