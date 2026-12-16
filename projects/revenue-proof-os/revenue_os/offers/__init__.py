"""The four offer engines. Each reads a customer's own export and returns findings with evidence.

    missed_calls   $97 service              which missed calls show no call back (trades shops)
    lead_review    $497 service             which leads have no documented next step (DFW real-estate teams)
    lien_notices   $79 self-serve tool      Texas lien notice dates from unpaid invoices (subcontractors)
    receivables    $19 self-serve tracker   which unpaid invoices to chase first (subcontractors and trades)

The two self-serve products run on the customer's own device. These engines run the same rules in the
back office when a client asks for the work done for them. lien_notices and lead_review's preview are
ports of the published browser tools, checked against vectors from those tools; see tests/golden.
"""
