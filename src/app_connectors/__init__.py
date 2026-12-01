"""Reusable, app-independent connector framework for Neha."""

from .framework import (
    AppCapability,
    AppConnector,
    AppConnectorRegistry,
    ConnectorExecution,
    ConnectorResult,
)

__all__ = [
    "AppCapability",
    "AppConnector",
    "AppConnectorRegistry",
    "ConnectorExecution",
    "ConnectorResult",
]
