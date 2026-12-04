# EdgeProof

**Local-First AI Agent Reliability, Evaluation, Routing and Security Platform**

> Status: Active development — early engineering stage.

EdgeProof is an experimental AI engineering platform designed to investigate, evaluate and improve the reliability of tool-using AI agents.

The platform combines simulated incident-response workflows, evidence-grounded diagnosis, deterministic evaluation, policy-enforced tool execution, durable audit journaling and locally hosted LLM inference.

## Current Implementation

- FastAPI backend and React + TypeScript frontend foundation.
- Deterministic microservice incident simulator.
- Tool-using incident-response agent with eight registered tools.
- Ollama integration using Qwen3.5 4B.
- Agent trajectory capture and deterministic diagnosis graders.
- Operator-token authorization and idempotency for state-changing simulator routes.
- Append-only, SHA-256 hash-chained audit journal.
- Fail-closed mutation behavior and journal recovery.
- Diagnosis scenario datasets and fixture validation.

## Currently Working On

- Improving evidence-grounded incident diagnosis.
- Completing real-model diagnosis evaluation.
- Frozen holdout and adversarial evaluation.
- Human-validated LLM judging.
- ML-based model routing.
- Production observability and evaluation-gated CI/CD.

## Engineering Principles

- Local-first inference and zero paid LLM API dependency.
- Reproducible evaluation.
- Independent security authorization.
- Evidence-based diagnosis.
- Fail-closed execution.
- Transparent reporting of failures and limitations.

## Hardware and Execution

Developed and tested locally using:
- Intel i5 12th Gen.
- 16 GB RAM.
- NVIDIA RTX 3050 4 GB VRAM.
- Ollama with Qwen3.5 4B.

## Current Limitations

This project is actively evolving. Diagnosis evaluation is incomplete, ML routing is not yet implemented, and the current simulator does not provide a general-purpose production incident environment.

Benchmark figures will be published only after the corresponding experiments are completed.

## Development Roadmap

1. Complete agent diagnosis and reliability evaluation.
2. Complete validated evaluation and failure-analysis pipelines.
3. Implement intelligent model routing.
4. Complete production observability and reliability engineering.
5. Integrate continuous improvement and gated deployment.

Contributions, technical feedback and architecture discussions are welcome.