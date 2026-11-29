"""Command line entry point for reproducible simulator seeding."""

import argparse

from sqlalchemy.orm import Session

from edgeproof.application.simulator import create_scenario, reset_simulator
from edgeproof.config import get_settings
from edgeproof.domain.simulator import ScenarioType
from edgeproof.infrastructure.database import build_engine


def main() -> None:
    """Reset and seed local data, optionally including one incident scenario."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--scenario", choices=[scenario.value for scenario in ScenarioType])
    args = parser.parse_args()
    engine = build_engine(get_settings().database_url)
    try:
        with Session(engine) as session:
            result = reset_simulator(session, args.seed)
            if args.scenario:
                incident = create_scenario(session, ScenarioType(args.scenario), args.seed)
                result["incident_id"] = incident.id
            print(result)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
