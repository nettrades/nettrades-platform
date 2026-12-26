"""One module for each kind of business system. A new one gets an entry here.

An adapter has:

    await adapter.test()              {"version": "19.0", "capabilities":
                                      {"crm.leads.search": ""}}: what the system
                                      can answer; else a reason
    await adapter.call(name, args)    the rows, as gateway/capabilities.py says
    await adapter.close()

It raises gateway.errors.ConnectorError and nothing else that a caller should
understand.
"""

from .odoo import Odoo

ADAPTERS = {"odoo": Odoo}
