"""Glasshouse: a mini clinical data platform with lineage from every answer down to bronze rows."""

import os

# Pydantic AI otherwise prints a banner and checks for updates over the network once a day.
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
