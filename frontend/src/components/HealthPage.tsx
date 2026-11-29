import { useEffect, useState } from "react";

import { fetchReadiness, type HealthResponse } from "../lib/health";

type HealthState =
  | { status: "checking" }
  | { status: "ready"; result: HealthResponse }
  | { status: "unavailable"; message: string };

export function HealthPage() {
  const [health, setHealth] = useState<HealthState>({ status: "checking" });

  useEffect(() => {
    let active = true;

    void fetchReadiness().then(
      (result) => {
        if (active) setHealth({ status: "ready", result });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "The API is unavailable";
          setHealth({ status: "unavailable", message });
        }
      },
    );

    return () => {
      active = false;
    };
  }, []);

  const statusLabel =
    health.status === "checking"
      ? "Checking API"
      : health.status === "ready"
        ? "API ready"
        : "API unavailable";

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="EdgeProof home">
          <span className="brand-mark" aria-hidden="true">
            E
          </span>
          <span>EdgeProof</span>
        </a>
        <span className="local-badge">
          <span className="status-dot" aria-hidden="true" /> Local control plane
        </span>
      </header>

      <section className="hero" aria-labelledby="page-title">
        <p className="eyebrow">REPOSITORY FOUNDATION</p>
        <h1 id="page-title">Your local AI control plane starts here.</h1>
        <p className="hero-copy">
          The foundation is online. Agent workflows, evaluations, and model
          routing will appear here in later phases.
        </p>
      </section>

      <section className="health-card" aria-labelledby="health-title">
        <div className="card-heading">
          <div>
            <p className="eyebrow">SYSTEM STATUS</p>
            <h2 id="health-title">Core services</h2>
          </div>
          <span
            className={`health-pill health-pill--${health.status}`}
            role="status"
          >
            <span className="status-dot" aria-hidden="true" /> {statusLabel}
          </span>
        </div>

        <div className="service-row">
          <span className="service-icon" aria-hidden="true">
            API
          </span>
          <div className="service-copy">
            <strong>EdgeProof API</strong>
            <span>FastAPI · local development</span>
          </div>
          <span className="service-status">
            {health.status === "ready"
              ? "Healthy"
              : health.status === "checking"
                ? "Checking"
                : "Offline"}
          </span>
        </div>

        {health.status === "ready" && (
          <div className="dependency-note" data-testid="dependency-status">
            SQLite readiness verified
          </div>
        )}
        {health.status === "unavailable" && (
          <div className="dependency-note dependency-note--error" role="alert">
            {health.message}. Start the API with <code>make dev</code>.
          </div>
        )}
      </section>

      <footer className="page-footer">
        <span>Designed for local-first operations.</span>
        <span>Phase 1 · Repository Foundation</span>
      </footer>
    </main>
  );
}
