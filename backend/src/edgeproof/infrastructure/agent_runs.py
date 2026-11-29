"""Persistence helpers for complete agent trajectories."""

from datetime import UTC, datetime

from sqlalchemy import delete
from sqlalchemy.orm import Session

from edgeproof.application.incident_agent import AgentExecution
from edgeproof.infrastructure.models import AgentRun, AgentStep


def save_execution(session: Session, run_id: str, execution: AgentExecution) -> AgentRun:
    """Insert or replace one run snapshot and its ordered tool trajectory."""
    run = session.get(AgentRun, run_id)
    if run is None:
        run = AgentRun(
            id=run_id,
            incident_id=execution.incident_id,
            status=execution.status,
            model_identifier=execution.model,
            conversation=execution.messages,
            report=execution.report.model_dump(mode="json") if execution.report else None,
            pending_tool_call=execution.pending_tool_call,
            error=execution.error,
            created_at=datetime.now(UTC),
        )
        session.add(run)
    else:
        run.status = execution.status
        run.model_identifier = execution.model
        run.conversation = execution.messages
        run.report = execution.report.model_dump(mode="json") if execution.report else None
        run.pending_tool_call = execution.pending_tool_call
        run.error = execution.error
        run.completed_at = (
            datetime.now(UTC) if execution.status in {"completed", "abstained", "failed"} else None
        )
        session.execute(delete(AgentStep).where(AgentStep.run_id == run_id))
    for step in execution.steps:
        session.add(
            AgentStep(
                run_id=run_id,
                sequence=step["sequence"],
                tool_name=step["tool"],
                arguments=step["arguments"],
                result=step["result"],
                status=step["status"],
            )
        )
    if execution.status in {"completed", "abstained", "failed"}:
        run.completed_at = datetime.now(UTC)
    session.commit()
    session.refresh(run)
    return run
