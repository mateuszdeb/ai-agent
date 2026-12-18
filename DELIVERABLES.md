# Project Deliverables

Start with the [final report](FINAL-REPORT.pdf) for the project decisions, results, and release recommendation. The [setup instructions](README.md#setup) cover installation and local Gemma configuration.

| Meeting | Deliverables |
| --- | --- |
| 1 — Project definition and agent loop | [Project brief](README.md#project-brief), [agent implementation](src/agent_project/agent.py), [successful run](evidence/trace_successful.jsonl), [step-limit run](evidence/trace_unsuccessful.jsonl) |
| 2 — Tools, function calling, and MCP | [Tool controls and trust boundary](README.md#tools-and-application-controls), [MCP instructions](README.md#local-mcp-server), [live tool adaptation trace](evidence/trace_multitool_adaptation.jsonl), [web approval evidence](evidence/ui_acceptance_report.md) |
| 3 — State, memory, RAG, and execution graphs | [RAG graph and demo instructions](README.md#state-memory-rag-and-execution-graphs), [fixed benchmark questions](tests/data/rag_eval_dataset.json), [model-driven retry trace](evidence/trace_rag_retry.jsonl), [Gemma results](evidence/rag_evaluation_local.md), [heuristic results](evidence/rag_evaluation_heuristic.md) |
| 4 — Vision, planning, safety, and evaluation | [Vision architecture](README.md#vision-architecture), [synthetic fixture manifest](tests/data/vision/manifest.json), [Vision evaluation](evidence/vision_evaluation_report.md), [real-receipt results](evidence/vision_real_receipt_results.json), [persistent read failure evidence](evidence/vision_persistent_tool_error.json) |
| 5 — Individual project presentation | [Final report](FINAL-REPORT.pdf), [live receipt demo command](README.md#match-a-receipt-locally), [demo trace A](evidence/trace_vision_demo_a.jsonl), [demo trace B](evidence/trace_vision_demo_b.jsonl) |
