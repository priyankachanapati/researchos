# Agent Architecture

**Status: ⏳ Planned (Phases 3–9). No agents are implemented yet.**

The approved design is in [ARCHITECTURE_PROPOSAL.md](ARCHITECTURE_PROPOSAL.md):
- §3 Agent responsibility matrix (8 agents + Adaptive Research Controller)
- §9 Agent communication (typed shared state, versioned artifacts, LangGraph)
- §10 Human-in-the-loop workflow (6 approval gates)
- §11 Coding & secure execution
- §12 Adaptive Research Controller
- §13 Neuro-symbolic implementation
- §14 Energy-aware implementation

Foundations already in place that the agents will build on:
- `research_stage` enum with the 8 stages in pipeline order (`projects.current_stage`).
- `actor_type = 'agent'` and the `app.actor_type`/`app.actor_id` settings, so agent writes are
  attributed in the audit log (`Database.system_transaction`).
- Versioned artifacts pattern (`research_questions`).

This document will be expanded with the implemented graph, state schema and prompts in Phase 3.
