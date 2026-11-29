export interface HealthResponse {
  status: "ready";
  dependencies: Record<string, "ready">;
}

export async function fetchReadiness(): Promise<HealthResponse> {
  const response = await fetch("/api/health/ready", {
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(`Readiness check returned HTTP ${response.status}`);
  }
  return (await response.json()) as HealthResponse;
}
