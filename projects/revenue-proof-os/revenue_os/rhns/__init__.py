"""The RHNS kernel: domain-agnostic parts of the cognitive cycle.

Generalized from the opportunity engine in ai-swarm-crypto-bounty-system, where each part was
proven against live data. The five RHNS layers map onto the cycle like this:

    REASON      perceive the records, apply symbolic rules to what they actually show
    HARMONY     link facts about the same subject across sources (knowledge graph)
    NAVIGATION  best-first evidence search and value x urgency x confidence routing
    STANDARDS   evidence levels, action authority, claim and integrity gates
    FEEDBACK    outcomes train the learned layer and procedural memory; reflection

Modules:
    store        one SQLite file per workspace, with a schema-version table
    graph        knowledge graph of pseudonymous subjects, with facts that expire
    learner      online logistic model over hashed features (doubt-only until mature)
    search       recursive best-first evidence search with back-up to siblings
    procedural   rule and evidence-step statistics confirmed or contradicted by outcomes
    episodes     one record per run, for drift against earlier runs
    deliberation System 2 checks: verdict, evidence, main doubt, what would change it
"""
