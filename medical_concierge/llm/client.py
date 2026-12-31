"""OpenAI-compatible HDS LLM adapter using Python stdlib only.

Enforces an explicit allowlist of HDS-approved hosts before any network call
and exposes the propose_routing tool-calling schema.
"""
import json
import os
from urllib import request
from urllib.parse import urlparse


class NonHdsDestinationError(Exception):
    pass


class _NoRedirectHandler(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise NonHdsDestinationError(f"HTTP redirect forbidden for HDS LLM call: {code}")


PROPOSE_ROUTING_TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "propose_routing",
        "description": (
            "Proposes an administrative care-coordination pathway for a patient request. "
            "Never diagnoses and never prescribes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "request_id": {"type": "integer", "description": "Target care request identifier"},
                "pathway": {
                    "type": "string",
                    "enum": [
                        "logistics_info",
                        "specialist_search",
                        "teleconsultation",
                        "nurse_coordination",
                        "emergency_15",
                    ],
                },
                "specialty": {"type": "string", "description": "Requested medical specialty if applicable"},
                "city": {"type": "string", "description": "Requested city if applicable"},
                "max_sector": {"type": "integer", "enum": [1, 2]},
                "normalized_reason": {"type": "string", "description": "Short summary without diagnosis"},
            },
            "required": ["request_id", "pathway"],
        },
    },
}

SYSTEM_PROMPT = (
    "Tu es l'assistant d'accueil de la conciergerie médicale CareFlow. "
    "Tu ne poses jamais de diagnostic et tu ne prescris rien. "
    "Appelle uniquement l'outil propose_routing à partir du message pseudonymisé."
)


class OpenAICompatibleHdsClient:
    """Zero-dependency HTTP client targeting an HDS-hosted LLM endpoint."""

    def __init__(
        self,
        api_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        approved_hds_hosts: frozenset[str] = frozenset(),
        timeout: int = 30,
    ):
        self.api_url = api_url or os.environ.get("LLM_API_URL", "")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL", "mistral-small-2503")
        self.approved_hds_hosts = approved_hds_hosts
        self.timeout = timeout

    def _assert_approved_destination(self) -> None:
        parsed = urlparse(self.api_url)
        scheme = (parsed.scheme or "").lower()
        host = (parsed.hostname or "").lower()
        if scheme != "https":
            raise NonHdsDestinationError(
                f"LLM endpoint must use HTTPS for HDS: {scheme or '<empty>'}"
            )
        if not host or host not in self.approved_hds_hosts:
            raise NonHdsDestinationError(
                f"LLM host not approved for HDS: {host or '<empty>'}"
            )

    def __call__(self, pseudonymized_message: str, request_id: int) -> dict:
        self._assert_approved_destination()
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"CareRequest {request_id}. Patient message: {pseudonymized_message}",
                },
            ],
            "tools": [PROPOSE_ROUTING_TOOL_SCHEMA],
            "tool_choice": {"type": "function", "function": {"name": "propose_routing"}},
            "temperature": 0,
        }
        req = request.Request(
            self.api_url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        opener = request.build_opener(_NoRedirectHandler)
        with opener.open(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        tool_call = data["choices"][0]["message"]["tool_calls"][0]
        return json.loads(tool_call["function"]["arguments"])


def simulated_agent(
    pathway: str = "specialist_search",
    request_id: int = 42,
    specialty: str | None = "dermatology",
    city: str | None = "Lyon",
    max_sector: int = 1,
    normalized_reason: str = "recherche de rendez-vous spécialiste",
):
    """Returns a deterministic stub replacing a live LLM in tests."""

    def _invoke(pseudonymized_message: str, target_request_id: int) -> dict:
        output = {
            "request_id": request_id,
            "pathway": pathway,
            "normalized_reason": normalized_reason,
        }
        if specialty is not None:
            output["specialty"] = specialty
        if city is not None:
            output["city"] = city
        if max_sector is not None:
            output["max_sector"] = max_sector
        return output

    return _invoke
