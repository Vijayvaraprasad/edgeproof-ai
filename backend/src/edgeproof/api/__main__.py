"""Run the local API server."""

import uvicorn


def main() -> None:
    """Start the development API on loopback only."""
    uvicorn.run("edgeproof.api.main:app", host="127.0.0.1", port=8000, reload=True)


if __name__ == "__main__":
    main()
