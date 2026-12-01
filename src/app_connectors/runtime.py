"""Runtime orchestration for Neha's app connectors and screen understanding.

The runtime composes the existing registry, vision provider and fail-closed
screen policy. Platform adapters remain explicitly injected; no app is
discovered or controlled implicitly.
"""
from typing import Optional
import os

from .framework import AppConnectorRegistry
from .screen_control import ScreenActionPolicy
from .vision import LocalOllamaVisionProvider, UnconfiguredVisionProvider, parse_vision_observation


class AppConnectorRuntime:
    def __init__(self, *, permission_checker=None):
        self.registry = AppConnectorRegistry(permission_checker=permission_checker)

    def register(self, connector):
        return self.registry.register(connector)

    def apps(self):
        return self.registry.list_apps()

    def connect(self, app_id):
        return self.registry.connect(app_id).to_dict()

    def disconnect(self, app_id):
        return self.registry.disconnect(app_id).to_dict()

    def execute(self, app_id, capability_id, arguments=None, *, actor="owner", approved=False):
        return self.registry.execute(
            app_id, capability_id, arguments, actor=actor, approved=approved
        ).to_dict()


class ScreenUnderstandingRuntime:
    """Analyse one owner-requested screenshot; never uploads it itself."""

    def __init__(self, *, vision_provider=None, allowed_packages=()):
        if vision_provider is None:
            model = os.environ.get("NEHA_VISION_MODEL", "").strip()
            if model:
                vision_provider = LocalOllamaVisionProvider(
                    model,
                    base_url=os.environ.get("NEHA_VISION_BASE_URL", "http://127.0.0.1:11434"),
                )
            else:
                vision_provider = UnconfiguredVisionProvider()
        self.vision_provider = vision_provider
        self.policy = ScreenActionPolicy(allowed_packages) if allowed_packages else None

    def analyse(self, image_bytes, *, package_name, captured_at, screen_width, screen_height):
        if not isinstance(image_bytes, bytes) or not image_bytes:
            raise ValueError("A non-empty screenshot byte string is required.")
        if len(image_bytes) > 12 * 1024 * 1024:
            raise ValueError("Screenshot exceeds the 12 MB processing limit.")
        if not isinstance(package_name, str) or not package_name.strip():
            raise ValueError("An active package name is required.")
        if self.policy is None:
            raise ValueError("No screen-control app allowlist is configured.")
        if package_name not in self.policy.allowed_packages:
            raise ValueError("The foreground app is not on Neha's screen-control allowlist.")
        payload = self.vision_provider.analyse(
            image_bytes,
            package_name=package_name,
            captured_at=captured_at,
            screen_width=screen_width,
            screen_height=screen_height,
        )
        return parse_vision_observation(
            payload,
            package_name=package_name,
            captured_at=captured_at,
            screen_width=screen_width,
            screen_height=screen_height,
        )

    def evaluate(self, observation, proposal, *, owner_approved=False, now=None):
        if self.policy is None:
            from .screen_control import ScreenPolicyResult
            return ScreenPolicyResult(False, "no_allowed_apps_configured")
        return self.policy.evaluate(
            observation, proposal, owner_approved=owner_approved, now=now
        )
