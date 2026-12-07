"""Control room v2: contracts at the handover points of a process, and the events of its runs.

The room stores what happened (and what did not) as data: the colour of a contract is its
stored status, never something the page works out. The page and both managers read through
:class:`lifeos.modules.room.service.Room`, so the owner sees what the AI sees.
"""
