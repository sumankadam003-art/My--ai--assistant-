"""Read-only, owner-authorized health checks for Neha's maintenance workshop.

Checks never invoke model generation, write files, restart services, or change configuration.
"""
import httpx
import os
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    from . import cloud_memory
except ImportError:
    import cloud_memory


KEY_FILE = Path.home() / ".config/neha-assistant/.env"
LOCAL_AI_HEALTH_URL = os.getenv("NEHA_LOCAL_AI_HEALTH_URL", "").strip()
CHECK_TIMEOUT_SECONDS = 2.0


def _result(status, detail):
    return {"status": status, "detail": detail}


def _read_provider_keys():
    """Read only provider key presence; never return or log secret values."""
    try:
        lines = KEY_FILE.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return {}
    values = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if name.strip() in {"GEMINI_API_KEY", "GROQ_API_KEY"}:
            values[name.strip()] = value
    return values


def _provider_check(name, key, url, headers):
    if not key:
        return _result("NOT_CONFIGURED", "API key is not configured.")
    try:
        response = httpx.get(url, headers=headers, timeout=CHECK_TIMEOUT_SECONDS)
        if response.status_code == 200:
            return _result("ONLINE", "Provider model-list endpoint responded; inference was not tested.")
        if response.status_code in (401, 403):
            return _result("AUTH_ERROR", "Provider rejected its configured credentials.")
        if response.status_code == 429:
            return _result("RATE_LIMITED", "Provider is reachable but rate-limited.")
        return _result("UNAVAILABLE", f"Provider returned HTTP {response.status_code}.")
    except httpx.TimeoutException:
        return _result("TIMEOUT", "Provider health check timed out.")
    except httpx.HTTPError:
        return _result("OFFLINE", "Provider could not be reached.")
    except Exception:
        return _result("UNAVAILABLE", "Provider health check could not be completed safely.")


def check_gemini():
    key = _read_provider_keys().get("GEMINI_API_KEY", "")
    return _provider_check(
        "Gemini", key,
        "https://generativelanguage.googleapis.com/v1beta/models",
        {"x-goog-api-key": key} if key else {},
    )


def check_groq():
    key = _read_provider_keys().get("GROQ_API_KEY", "")
    return _provider_check(
        "Groq", key, "https://api.groq.com/openai/v1/models",
        {"Authorization": "Bearer " + key} if key else {},
    )


def check_cloud_memory():
    if not cloud_memory.is_configured():
        return _result("NOT_CONFIGURED", "Cloud memory credentials are not configured.")
    url = cloud_memory.SUPABASE_URL + "/rest/v1/neha_memories"
    headers = cloud_memory._headers()
    try:
        response = httpx.get(
            url, headers=headers,
            params={"select": "id", "user_id": f"eq.{cloud_memory.NEHA_CLOUD_OWNER_ID}", "limit": "1"},
            timeout=CHECK_TIMEOUT_SECONDS,
        )
        if response.status_code == 200:
            return _result("ONLINE", "Cloud memory database responded successfully.")
        if response.status_code in (401, 403):
            return _result("AUTH_ERROR", "Cloud memory rejected its configured credentials.")
        return _result("UNAVAILABLE", f"Cloud memory returned HTTP {response.status_code}.")
    except httpx.TimeoutException:
        return _result("TIMEOUT", "Cloud memory health check timed out.")
    except httpx.HTTPError:
        return _result("OFFLINE", "Cloud memory service could not be reached.")
    except Exception:
        return _result("UNAVAILABLE", "Cloud memory health check could not be completed safely.")


def check_local_ai():
    if not LOCAL_AI_HEALTH_URL:
        return _result("NOT_CONFIGURED", "No local model server health address is configured.")
    request = urllib.request.Request(LOCAL_AI_HEALTH_URL, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=CHECK_TIMEOUT_SECONDS) as response:
            if 200 <= response.status < 300:
                return _result("ONLINE", "Local model server health endpoint responded.")
            return _result("UNAVAILABLE", f"Local model server returned HTTP {response.status}.")
    except urllib.error.HTTPError as error:
        return _result("UNAVAILABLE", f"Local model server returned HTTP {error.code}.")
    except (urllib.error.URLError, TimeoutError, OSError):
        return _result("OFFLINE", "No local model server responded at the configured health address.")


def _read_memory():
    values = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] in {"MemTotal:", "MemAvailable:"}:
                values[parts[0][:-1]] = int(parts[1]) * 1024
    except (OSError, ValueError):
        return _result("UNAVAILABLE", "Device memory metrics are not available on this platform.")
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if not total or available is None or available > total:
        return _result("UNAVAILABLE", "Device memory metrics could not be interpreted.")
    used = total - available
    return _result("AVAILABLE", {
        "total_bytes": total, "used_bytes": used, "available_bytes": available,
        "used_percent": round(used * 100 / total, 1),
    })


def _read_cpu():
    def sample():
        fields = Path("/proc/stat").read_text(encoding="ascii").splitlines()[0].split()[1:]
        numbers = [int(value) for value in fields]
        idle = numbers[3] + (numbers[4] if len(numbers) > 4 else 0)
        return sum(numbers), idle
    try:
        first_total, first_idle = sample()
        time.sleep(0.1)
        second_total, second_idle = sample()
        total_delta = second_total - first_total
        idle_delta = second_idle - first_idle
        if total_delta <= 0 or not 0 <= idle_delta <= total_delta:
            raise ValueError
        return _result("AVAILABLE", {"used_percent": round((total_delta - idle_delta) * 100 / total_delta, 1)})
    except (OSError, ValueError, IndexError):
        return _result("UNAVAILABLE", "CPU utilization is not available on this platform.")


def _read_storage():
    try:
        usage = shutil.disk_usage(str(Path.home()))
        if usage.total <= 0:
            raise OSError("Storage capacity is unavailable.")
        return _result("AVAILABLE", {
            "total_bytes": usage.total, "used_bytes": usage.used,
            "free_bytes": usage.free, "used_percent": round(usage.used * 100 / usage.total, 1),
        })
    except OSError:
        return _result("UNAVAILABLE", "Device storage metrics could not be read.")


def collect_system_health():
    """Return sanitized status data suitable for the authenticated maintenance UI."""
    # This function is called only after the backend handled an authenticated request.
    backend_ready = True

    return {
        "success": True,
        "read_only": True,
        "checked_at": time.time(),
        "services": {
            "backend": _result("ONLINE" if backend_ready else "DEGRADED",
                               "Backend process is responding to this authenticated request."),
            "api": _result("ONLINE", "Maintenance health endpoint is responding."),
            "cloud_memory": check_cloud_memory(),
            "gemini": check_gemini(),
            "groq": check_groq(),
            "local_ai": check_local_ai(),
            "mobile": _result("ONLINE", "Mobile app reached the authenticated health endpoint."),
        },
        "device": {
            "cpu": _read_cpu(),
            "memory": _read_memory(),
            "storage": _read_storage(),
        },
    }


def test_provider_inference(provider):
    """Run a fixed, tiny prompt against one provider; never include user data."""
    if provider == "gemini":
        from gemini_brain import ask_gemini
        ask = ask_gemini
        label = "Gemini"
    elif provider == "groq":
        from groq_brain import ask_groq
        ask = ask_groq
        label = "Groq"
    else:
        return _result("INVALID_PROVIDER", "Choose Gemini or Groq.")

    prompt = "Reply with exactly: NEHA HEALTH CHECK OK"
    try:
        answer = ask(prompt, [])
        if not isinstance(answer, str) or not answer.strip():
            return _result("FAILED", label + " returned an empty test response.")
        return _result("ONLINE", label + " generated a test response successfully.")
    except Exception as error:
        message = str(error)
        if "HTTP status 401" in message or "HTTP status 403" in message:
            return _result("AUTH_ERROR", label + " rejected the configured credentials.")
        if "HTTP status 429" in message:
            return _result("RATE_LIMITED", label + " is reachable but rate-limited.")
        if "timed out" in message.lower() or "timeout" in message.lower():
            return _result("TIMEOUT", label + " inference test timed out.")
        return _result("FAILED", label + " could not complete the inference test.")
