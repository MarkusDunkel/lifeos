"""Job postings as the modules see them.

The types live in :mod:`lifeos.core.postings`, because the connectors that fetch postings
build them too and a connector never imports a module.
"""

from lifeos.core.postings import ID_PATTERN, SOURCE_PATTERN, Location, Posting, Salary

__all__ = ["ID_PATTERN", "SOURCE_PATTERN", "Location", "Posting", "Salary"]
