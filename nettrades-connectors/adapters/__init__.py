"""One module for each kind of business system. A new one gets an entry here.

An adapter has:

    await adapter.test()              {"version": "19.0", "capabilities":
                                      {"crm.leads.search": ""}}: what the system
                                      can answer; else a reason
    await adapter.call(name, args)    the rows, as gateway/capabilities.py says
    await adapter.close()

One that can also change something has these three as well (#293):

    await adapter.can_change()        {"crm.leads.create": ""}: as in test()
    await adapter.look(name, args)    {"record": {...} or None, "fields": [{"name",
                                      "old", "new"}]}: what the change would
                                      do. It changes nothing
    await adapter.change(name, args)  {"id": ...} once the system itself has said
                                      that it is done. It is sent once: when no
                                      answer comes, the error is "unknown"

One whose answers depend on what an administrator opened in it, as in a
database, also has:

    adapter.under(rules)              the same system with the rules of the
                                      connection; it is asked through this
    await adapter.views(text, names)  {"views": [{"view", "about", "columns"}],
                                      "more"}: what could be opened

It raises gateway.errors.ConnectorError and nothing else that a caller should
understand.
"""

from .odoo import Odoo
from .smtp import Smtp
from .sql import Sql
from .web_search import Brave, SearXng

ADAPTERS = {"odoo": Odoo, "postgresql": Sql}
# What searches the web for the chat. Connected in the same place, and never
# offered to an agent.
ADAPTERS |= {"web-searxng": SearXng, "web-brave": Brave}
# What the platform itself uses. Nobody can connect these as a business system,
# and agents can't ask them.
OWN = {"smtp": Smtp}
