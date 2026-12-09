"""Persistence of the identity module: ORM mappings and data access (Block 2.3).

Internal to the identity module (Architecture §4.4): other modules never import
from here. ``migrations/env.py`` imports ``models`` so that Alembic sees the
module's tables.
"""
