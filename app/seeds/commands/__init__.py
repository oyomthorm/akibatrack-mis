"""CLI subcommand groups extracted from app/cli.py per debt [92c-b].

Each module defines one @click.group plus its subcommands. Subcommands are
siblings of the group (Click decorator wiring), not lexically nested.
"""
