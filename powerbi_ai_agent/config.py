"""Configuration — environment variables only. No credentials are ever
hardcoded or committed. Copy `.env.example` to `.env` and fill it in.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv is optional
    def load_dotenv(*a, **k):  # type: ignore
        return False

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    # --- LLM ---
    llm_provider: str = _env("LLM_PROVIDER", "rule_based")  # rule_based | openai | ollama | gemini
    llm_model: str = _env("LLM_MODEL", "rule-based-v1")
    llm_api_key: str = _env("LLM_API_KEY", "")
    llm_base_url: str = _env("LLM_BASE_URL", "")  # OpenAI-compatible endpoint / Ollama host
    llm_timeout_seconds: int = int(_env("LLM_TIMEOUT_SECONDS", "60"))
    google_api_key: str = _env("GOOGLE_API_KEY", "")
    google_project_display_name: str = _env("GOOGLE_PROJECT_DISPLAY_NAME", "")
    google_project_name: str = _env("GOOGLE_PROJECT_NAME", "")
    google_project_id: str = _env("GOOGLE_PROJECT_ID", "")
    google_project_number: str = _env("GOOGLE_PROJECT_NUMBER", "")

    # --- Power BI ---
    pbi_mode: str = _env("PBI_MODE", "local")  # local | rest | xmla | desktop
    pbi_dataset_id: str = _env("PBI_DATASET_ID", "")
    pbi_workspace_id: str = _env("PBI_WORKSPACE_ID", "")
    pbi_access_token: str = _env("PBI_ACCESS_TOKEN", "")
    pbi_tenant_id: str = _env("PBI_TENANT_ID", "")
    pbi_client_id: str = _env("PBI_CLIENT_ID", "")
    pbi_client_secret: str = _env("PBI_CLIENT_SECRET", "")
    pbi_xmla_endpoint: str = _env("PBI_XMLA_ENDPOINT", "")
    pbi_desktop_port: int = int(_env("PBI_DESKTOP_PORT", "0"))

    # --- Safety limits ---
    dax_timeout_seconds: int = int(_env("DAX_TIMEOUT_SECONDS", "30"))
    dax_max_rows: int = int(_env("DAX_MAX_ROWS", "1000"))
    dax_max_cells: int = int(_env("DAX_MAX_CELLS", "100000"))
    agent_max_steps: int = int(_env("AGENT_MAX_STEPS", "8"))

    # --- Local test mode ---
    sample_data_dir: str = _env(
        "PBI_SAMPLE_DATA_DIR",
        str(Path(__file__).resolve().parent.parent / "data" / "sample"),
    )
    language: str = _env("AGENT_LANGUAGE", "en")  # en | ar

    @property
    def has_pbi_credentials(self) -> bool:
        return bool(self.pbi_access_token or (self.pbi_tenant_id and self.pbi_client_id))

    def redacted(self) -> dict:
        """Safe to log: never includes secret values."""
        return {
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "google_project_display_name": self.google_project_display_name,
            "google_project_name": self.google_project_name,
            "google_project_id": self.google_project_id,
            "google_project_number": self.google_project_number,
            "has_google_api_key": bool(self.google_api_key),
            "pbi_mode": self.pbi_mode,
            "pbi_dataset_id": self.pbi_dataset_id[:8] + "…" if self.pbi_dataset_id else "",
            "has_access_token": bool(self.pbi_access_token),
            "has_client_secret": bool(self.pbi_client_secret),
            "dax_timeout_seconds": self.dax_timeout_seconds,
            "dax_max_rows": self.dax_max_rows,
        }


settings = Settings()
