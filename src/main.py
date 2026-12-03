import json
import os
from pathlib import Path
from local_owner_auth import LocalOwnerAuth, OwnerAccountError
from intent_interpreter import interpret_request
from actions import run_action
from plugin_manager import ActionPluginManager
from memory_sync import save_memory_safely
from cloud_memory import NEHA_CLOUD_OWNER_ID
from neha_gateway import NehaGateway
from web_search import web_search
from voice import listen, speak
from memory_brain import suggest_memories
from memory import MemoryStoreError, load_memories, save_memory, delete_memory
from chat_history import load_history, save_history
from action_service_factory import build_authorized_action_service
from action_authorization import ApprovalStore
from capability_registry import DEFAULT_CAPABILITY_REGISTRY
from control_plane.authorization import CentralAuthorizationService
from control_plane.capabilities import UnifiedCapabilityRegistry
from control_plane.execution import CentralExecutionEngine

class BrainManager:
    def __init__(self):
        self.brains = {}

    def register(self, name, brain):
        self.brains[name] = brain

    def ask(self, prompt, history=None):
        if not self.brains:
            return "No AI brain configured yet. Add a provider first."
        for name, brain in self.brains.items():
            try:
                if name == "Neha-Groq":
                    return f"[{name}] {brain(prompt, history)}"
                return f"[{name}] {brain(prompt)}"
            except Exception as e:
                print(f"{name} failed: {e}")
        return "All configured AI brains failed."

def approve_action(description):
    print(f"Neha: Sir, should I {description} to help you?")
    answer = input("Approve? (yes/no): ").strip().lower()
    return answer in ("yes", "y")




def _execute_cli_builtin(action_service, *, descriptor, arguments, owner_id):
    """Termux adapter called only after central authorization consumes approval."""
    action = descriptor.get("legacy_action")
    if not isinstance(action, str) or not action:
        return {
            "status": "failed",
            "message": "Built-in capability metadata is invalid.",
            "data": {"verification": "not_performed"},
        }
    try:
        action_service._find_action(action)
        clean_arguments = action_service._validate_arguments(action, arguments)
        result = action_service._bridge.execute(
            action, arguments=clean_arguments, actor=owner_id, approved=True,
        )
        payload = result.to_dict() if hasattr(result, "to_dict") else result
        if not isinstance(payload, dict):
            raise ValueError("Action engine returned an invalid result.")
    except Exception:
        return {
            "status": "failed",
            "message": "Termux action failed safely.",
            "data": {"action": action, "verification": "not_performed"},
        }
    status = "unverified" if payload.get("status") == "executed_unverified" else "failed"
    return {
        "status": status,
        "message": payload.get("message") if isinstance(payload.get("message"), str) else "Termux action failed safely.",
        "data": {
            "action": action,
            "verification": payload.get("verification", "not_performed"),
            "legacy_status": payload.get("status"),
        },
    }


def build_cli_control_plane(auth, action_manager):
    """Construct the same central authorization and execution path used by the API."""
    approval_store = ApprovalStore(ttl_seconds=120)
    action_service = build_authorized_action_service(
        action_manager, owner_auth=auth, approval_store=approval_store,
    )
    capability_registry = UnifiedCapabilityRegistry(
        builtin_registry=DEFAULT_CAPABILITY_REGISTRY,
    )
    allowed_permissions = {
        item.strip() for item in os.environ.get("NEHA_ACTION_PERMISSIONS", "").split(",")
        if item.strip()
    }
    central_authorization = CentralAuthorizationService(
        owner_id=auth.owner_id,
        session_verifier=auth.verify_session,
        capability_registry=capability_registry,
        permission_checker=lambda actor, permission: (
            actor == auth.owner_id and permission in allowed_permissions
        ),
        approval_store=approval_store,
    )
    execution_engine = CentralExecutionEngine(
        authorization_service=central_authorization,
        adapters={
            "python": lambda **kwargs: _execute_cli_builtin(action_service, **kwargs),
        },
    )
    return action_service, central_authorization, execution_engine


def execute_plugin(action_service, central_authorization, execution_engine, token, name, description):
    if not approve_action(description):
        print("Neha: Okay, sir. Cancelled.")
        return
    try:
        action_service._find_action(name)
        arguments = action_service._validate_arguments(name, {})
        capability = DEFAULT_CAPABILITY_REGISTRY.get_by_legacy_action(name)
        approval = central_authorization.request_approval(
            token, capability.tool_id, arguments, owner_confirmed=True,
        )
        outcome = execution_engine.execute(
            token, capability.tool_id, arguments,
            target="python", approval_token=approval["approval_token"],
        )
        if outcome.status == "unverified":
            print("Neha: Attempted; completion was not independently verified.")
            print("Neha:", outcome.message)
        else:
            print("Neha: Action status:", outcome.status)
            print("Neha:", outcome.message)
    except Exception:
        print("Neha: The action was denied or failed safely.")


def _termux_login():
    auth = LocalOwnerAuth(session_ttl_seconds=None)
    session_path = Path("data/termux_session.json")
    session_path.parent.mkdir(parents=True, exist_ok=True)
    token = None
    try:
        saved = json.loads(session_path.read_text(encoding="utf-8"))
        token = saved.get("access_token") if isinstance(saved, dict) else None
    except (OSError, ValueError):
        token = None
    if token and auth.verify_session(token):
        return auth, token
    session_path.unlink(missing_ok=True)
    challenge = auth.create_challenge()
    print("Neha owner challenge:", challenge["challenge"])
    answer = input("Login response: ").strip()
    result = auth.login_challenge(challenge["challenge_id"], answer)
    if not result:
        raise SystemExit("Login failed or challenge expired. Restart Neha for a new challenge.")
    token = result["access_token"]
    temp = session_path.with_suffix(".tmp")
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"access_token": token}, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, session_path)
    os.chmod(session_path, 0o600)
    return auth, token


def main():
    auth, session_token = _termux_login()
    manager = NehaGateway()
    action_manager = ActionPluginManager()
    builtins = {
        "battery": ("battery", "device.battery"),
        "volume up": ("volume up", "device.volume"),
        "volume down": ("volume down", "device.volume"),
        "mute music": ("mute music", "device.volume"),
        "camera": ("open camera", "device.camera"),
        "open youtube": ("open youtube", "app.youtube"),
        "open google": ("open google", "app.google"),
        "open gmail": ("open gmail", "app.gmail"),
        "open maps": ("open maps", "app.maps"),
        "open instagram": ("open instagram", "app.instagram"),
        "toast": ("toast", "device.notification"),
        "speak": ("speak", "device.speech"),
    }
    for name, (command, permission) in builtins.items():
        action_manager.register(
            name, name.replace("_", " "), 
            lambda command=command: run_action(command),
            permission, True,
            "device" if permission.startswith("device.") else "apps"
        )
    action_service, central_authorization, execution_engine = build_cli_control_plane(
        auth, action_manager,
    )
    print("My AI Assistant — Multi-Brain Core")
    print("Type 'exit' to quit.")
    history = load_history()
    messages_since_memory_check = 0
    while True:
        prompt = input("\nYou (or /voice): ").strip()

        if prompt == "/voice":
            try:
                speak("I am listening")
            except Exception as e:
                print(f"Speech output unavailable: {e}")

            prompt = listen()

            if not prompt or not prompt.strip():
                print("I couldn't hear you. Please try again.")
                continue

            prompt = prompt.strip()
            print("You said:", prompt)
        if prompt.lower() in ("exit", "quit"):
            break

        if prompt.lower() == "/logout":
            auth.logout(session_token)
            Path("data/termux_session.json").unlink(missing_ok=True)
            print("Neha: Logged out. A fresh challenge is required next time.")
            break

        if prompt == "/memories":
            try:
                memories = load_memories()
            except MemoryStoreError as exc:
                print(f"Neha: Cannot read memories safely: {exc}")
                continue
            for i, fact in enumerate(memories, 1):
                print(f"{i}. {fact}")
            continue

        if prompt == "/remember":
            fact = input("Memory to save: ").strip()
            if fact and input("Save memory? (y/yes/no): ").strip().lower() in ("y", "yes"):
                status = save_memory_safely(fact, user_id=NEHA_CLOUD_OWNER_ID)
                messages = {
                    "cloud": "Saved to cloud.",
                    "cloud_local_failed": "Saved to cloud, but local backup failed.",
                    "queued": "Saved locally; queued for cloud sync.",
                    "local_only": "Saved locally, but could not queue cloud sync.",
                    "failed": "Save failed; memory was not confirmed saved.",
                }
                print("Neha:", messages.get(status, "Unknown save status."))
            continue

        if prompt == "/forget":
            try:
                memories = load_memories()
            except MemoryStoreError as exc:
                print(f"Neha: Cannot modify memories safely: {exc}")
                continue
            for i, fact in enumerate(memories, 1):
                print(f"{i}. {fact}")
            try:
                index = int(input("Number to forget: ")) - 1
                if 0 <= index < len(memories):
                    print(f"Selected memory: {memories[index]}")
                    confirm = input("Permanently delete this memory? (yes/no): ").strip().lower()
                    if confirm in ("yes", "y"):
                        print("Deleted." if delete_memory(index) else "Deletion failed.")
                    else:
                        print("Deletion cancelled.")
                else:
                    print("Invalid number.")
            except ValueError:
                print("Enter a valid number.")
            continue

        natural = prompt.lower().strip().rstrip("?!.")

        search_prefixes = (
            "/search ",
            "search the web for ",
            "search online for ",
            "search the internet for ",
            "look up ",
            "find online ",
            "look for ",
            "search for ",
            "find the latest ",
            "latest news about ",
        )

        matched_prefix = next(
            (prefix for prefix in search_prefixes
             if prompt.lower().startswith(prefix)),
            None
        )

        if matched_prefix:
            query = prompt[len(matched_prefix):].strip()
            print("Neha:", web_search(query))
            continue

        if prompt.lower() == "/search":
            print("Neha: Please provide a search query.")
            continue

        if any(word in natural for word in (
            "battery", "how much charge", "power level"
        )):
            execute_plugin(action_service, central_authorization, execution_engine, session_token, "battery", "check your battery level")
            continue

        if natural.startswith(("open ", "launch ", "start ")):
            app = natural.split(maxsplit=1)[1].strip().rstrip("?.!,")
            for suffix in (" for me", " please", " now", " the app"):
                if app.endswith(suffix):
                    app = app[:-len(suffix)].strip()
            name = "camera" if app == "camera" else "open " + app
            if action_manager.get_action(name):
                execute_plugin(action_service, central_authorization, execution_engine, session_token, name, natural)
            else:
                print("Neha: That app isn't registered yet.")
            continue

        if prompt.lower() in ("/battery", "/toast", "/speak"):
            action = prompt.lower().replace("/", "")
            execute_plugin(action_service, central_authorization, execution_engine, session_token, action, action)
            continue

        action_verbs = (
            "open", "launch", "start", "increase", "decrease",
            "raise", "lower", "mute", "take", "click", "capture",
            "turn on", "turn off",
        )
        action_targets = (
            "battery", "charge", "power level", "volume", "music",
            "camera", "youtube", "google", "gmail", "maps",
            "instagram", "photo", "picture",
        )
        needs_action_interpretation = (
            bool(prompt)
            and any(word in natural for word in action_verbs)
            and any(word in natural for word in action_targets)
        )
        interpreted = (
            interpret_request(prompt)
            if needs_action_interpretation
            else {"type": "chat"}
        )
        if interpreted.get("type") == "error":
            print(f"Neha: {interpreted.get('message', 'Action interpretation failed.')}")
            continue

        if interpreted.get("type") == "action":
            action = interpreted["action"]
            action_commands = {
                "battery": ("battery", "check your battery level"),
                "volume up": ("volume up", "increase the volume"),
                "volume down": ("volume down", "decrease the volume"),
                "mute music": ("mute music", "mute the music"),
                "camera": ("open camera", "open the camera"),
                "open youtube": ("open youtube", "open YouTube"),
                "open google": ("open google", "open Google"),
                "open gmail": ("open gmail", "open Gmail"),
                "open maps": ("open maps", "open Maps"),
                "open instagram": ("open instagram", "open Instagram"),
            }
            if action not in action_commands:
                print("Neha: Sorry, I don't support that action yet.")
                continue

            command, description = action_commands[action]
            name = "camera" if action == "camera" else action
            execute_plugin(action_service, central_authorization, execution_engine, session_token, name, description)
            continue

        if prompt:
            try:
                answer = manager.ask(prompt, history, user_id=NEHA_CLOUD_OWNER_ID)
            except Exception as e:
                print(f"Neha: I couldn't get an AI response. Please try again. ({e})")
                continue

            print("Assistant:", answer)
            try:
                speak(answer)
            except Exception as e:
                print(f"Speech output unavailable: {e}")

            history.extend([
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": answer}
            ])
            history = history[-40:]
            if not save_history(history):
                print("Neha: Warning: conversation history could not be saved.")

            messages_since_memory_check += 2
            if messages_since_memory_check >= 6:
                messages_since_memory_check = 0
                conversation = "\n".join(
                    f"{m['role']}: {m['content']}"
                    for m in history[-6:]
                )
                try:
                    suggested_facts = suggest_memories(conversation)
                except Exception as e:
                    print(f"Neha: Memory suggestions unavailable: {e}")
                    suggested_facts = []

                try:
                    existing_memories = load_memories()
                except MemoryStoreError as exc:
                    print(f"Neha: Memory suggestions cannot be saved safely: {exc}")
                    existing_memories = None

                for fact in suggested_facts:
                    if existing_memories is not None and fact not in existing_memories:
                        print(f"Neha suggests saving: {fact}")
                        if input("Save this memory? (y/n): ").strip().lower() in ("y", "yes"):
                            status = save_memory_safely(fact)
                            messages = {
                                "cloud": "Saved to cloud and locally.",
                                "cloud_local_failed": "Saved to cloud, but local backup failed.",
                                "queued": "Saved locally; queued for cloud sync.",
                                "local_only": "Saved locally, but could not queue cloud sync.",
                                "failed": "Save failed; memory was not confirmed saved.",
                            }
                            print("Neha:", messages.get(status, "Memory save status unknown."))


if __name__ == "__main__":
    main()
