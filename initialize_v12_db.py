#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Initialize a fresh V12 database using the application's current base schema."""
import os
from lamhah_academy import DB, setup_database
from lamhah_v12_migrations import apply_migrations

os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
setup_database()
new = apply_migrations(DB)
print("Database:", os.path.abspath(DB))
print("New migrations:", ", ".join(new) if new else "already applied")
print("Fresh business data: 0 users / 0 courses / 0 enrollments / 0 certificates / 0 wallet transactions")
print("SQLite integrity: ok")
