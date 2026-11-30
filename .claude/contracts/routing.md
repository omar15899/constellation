# Routing

The current agent establishes scope before non-trivial work. Routing is a
reasoning step, not a separate agent call or an additional approval.

1. Identify the intended result and relevant git roots from the registry and
   repository contracts. The workspace has its own Git root and no numeric tier.
2. Answer conceptual questions directly. Search within the authorized roots
   and use native Git to inspect checkout state.
3. Use the local discovery and registry validators for classification and
   metadata, and read the tier and perimeter policies for dependency boundaries.
4. Follow the [multi-repository workflow](multi_repo_workflow.md) for work
   spanning multiple roots. Use the affected lab’s local contracts, including
   its authorization limits for execution or real money.
5. Requests to write in OmarOS belong to its workflow. Do not write vault
   material from the hub. Technical discussion does not itself require vault work.

Keep obvious routing brief. Inspect evidence before asking about ambiguity;
ask only when it changes the target, authority or intended outcome. When asked
to explain routing, report the operation, targets, workflow and justification.
No fixed envelope is required for ordinary tasks.
