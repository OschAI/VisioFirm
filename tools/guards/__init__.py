"""Fail on a new breach of the code rules. The lists of today's breaches may only shrink.

python -m tools.guards          # each file and function, against tools/guards.toml
python -m tools.guards --mypy   # mypy, against the modules excused in pyproject.toml and their counts
"""
