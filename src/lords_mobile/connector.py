"""Lords Mobile adapter exposed through Neha's shared app connector contract.

A platform-specific implementation of ShieldGameAdapter is still required.
This class is the reusable-framework bridge, not an Android screen controller.
"""
import json

try:
    from ..app_connectors import AppCapability, ConnectorExecution
except ImportError:
    from app_connectors import AppCapability, ConnectorExecution

from .renewal import ActivationAttempt, GameShieldState, ShieldGameAdapter


class LordsMobileConnector:
    app_id = "lords_mobile"
    display_name = "Lords Mobile"

    READ_STATE = "lords_mobile.read_shield_state"
    ACTIVATE_SHIELD = "lords_mobile.activate_shield"

    def __init__(self, game_adapter: ShieldGameAdapter):
        if not callable(getattr(game_adapter, "read_state", None)):
            raise TypeError("game_adapter must implement read_state().")
        if not callable(getattr(game_adapter, "activate_shield", None)):
            raise TypeError("game_adapter must implement activate_shield().")
        self.game_adapter = game_adapter
        self._connected = False

    def capabilities(self):
        return (
            AppCapability(
                self.READ_STATE,
                "Read current shield expiry and available shield inventory.",
                required_permissions=("game.lords_mobile.read",),
                requires_approval=False,
                input_schema={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
            ),
            AppCapability(
                self.ACTIVATE_SHIELD,
                "Attempt to activate one selected shield inventory item.",
                required_permissions=("game.lords_mobile.activate",),
                requires_approval=True,
                input_schema={"type": "object", "properties": {"item_id": {"type": "string", "minLength": 1}}, "required": ["item_id"], "additionalProperties": False},
            ),
        )

    def connect(self):
        # Do a real read before reporting a connection; do not assume app presence.
        snapshot = self.game_adapter.read_state()
        if not isinstance(snapshot, GameShieldState):
            return False
        self._connected = True
        return True

    def disconnect(self):
        self._connected = False

    def is_connected(self):
        return self._connected

    def read_state(self):
        if not self._connected:
            raise RuntimeError("Lords Mobile connector is not connected.")
        return self.game_adapter.read_state()

    def activate_shield(self, item_id):
        if not self._connected:
            return ActivationAttempt(False, "Lords Mobile connector is not connected.")
        return self.game_adapter.activate_shield(item_id)

    def execute(self, capability_id, arguments):
        if not self._connected:
            return ConnectorExecution(False, "unavailable", "Lords Mobile is not connected.")
        if capability_id == self.READ_STATE:
            if arguments:
                return ConnectorExecution(False, "failed", "Read-state takes no arguments.")
            try:
                state = self.game_adapter.read_state()
                if not isinstance(state, GameShieldState):
                    return ConnectorExecution(False, "failed", "Game adapter returned invalid state.")
                payload = {
                    "shield_active": state.shield_active,
                    "expires_at": state.expires_at.isoformat() if state.expires_at else None,
                    "inventory": [
                        {
                            "item_id": item.item_id,
                            "duration_seconds": item.duration_seconds,
                            "quantity": item.quantity,
                        }
                        for item in state.inventory
                    ],
                }
                return ConnectorExecution(
                    True, "completed", json.dumps(payload, sort_keys=True),
                    verification="verified",
                )
            except Exception:
                return ConnectorExecution(False, "unavailable", "Live game state could not be read.")
        if capability_id == self.ACTIVATE_SHIELD:
            item_id = arguments.get("item_id")
            if not isinstance(item_id, str) or not item_id.strip() or set(arguments) != {"item_id"}:
                return ConnectorExecution(False, "failed", "A valid item_id is required.")
            try:
                attempt = self.game_adapter.activate_shield(item_id)
            except Exception:
                return ConnectorExecution(False, "unverified", "Activation attempt raised an error.")
            if not isinstance(attempt, ActivationAttempt):
                return ConnectorExecution(False, "unverified", "Game adapter returned an invalid activation result.")
            if not attempt.accepted:
                return ConnectorExecution(False, "failed", attempt.detail or "Game rejected activation.")
            # An accepted tap is not proof of renewal. The coordinator must read back expiry.
            return ConnectorExecution(
                True, "unverified", attempt.detail or "Activation attempted; read-back verification required."
            )
        return ConnectorExecution(False, "failed", "Unsupported Lords Mobile capability.")
