from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader; real environment variables always win."""
    path = path or PROJECT_ROOT / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(slots=True)
class BudgetConfig:
    max_turns: int = 12
    max_context_tokens: int = 24_000
    max_total_tokens: int = 200_000
    max_cost_usd: float = 0.08
    max_seconds: float = 240.0
    max_tool_calls: int = 40
    tool_timeout_seconds: float = 20.0
    max_tool_result_chars: int = 6_000


@dataclass(slots=True)
class LLMConfig:
    provider: str = "deepseek"
    model: str = "deepseek-chat"
    base_url: str = "https://api.deepseek.com"
    api_key: str = ""
    temperature: float = 0.1
    max_output_tokens: int = 4_000
    timeout_seconds: float = 60.0


@dataclass(slots=True)
class SpringSettings:
    backend: str = "spring"
    config_path: Path = PROJECT_ROOT / "config" / "spring.yaml"
    clickhouse_url: str = "http://localhost:8123"
    clickhouse_database: str = "devops"
    clickhouse_user: str = "devops_agent"
    clickhouse_password: str = "devops_agent_readonly"
    timeout_seconds: float = 15.0
    sync_minutes: int = 120
    sync_bucket_seconds: int = 300
    max_logs: int = 5_000
    slow_request_ms: int = 3_000
    auto_scan_seconds: int = 300

    @classmethod
    def load(cls, root: Path) -> "SpringSettings":
        path = Path(os.getenv("TRACEPILOT_SPRING_CONFIG", root / "config" / "spring.yaml"))
        data: dict[str, Any] = {}
        if path.is_file():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        ch = data.get("clickhouse") or {}
        sync = data.get("sync") or {}
        return cls(
            backend=os.getenv("TRACEPILOT_BACKEND", "spring").strip().lower(),
            config_path=path,
            clickhouse_url=os.getenv("TRACEPILOT_CLICKHOUSE_URL", ch.get("url", "http://localhost:8123")),
            clickhouse_database=os.getenv(
                "TRACEPILOT_CLICKHOUSE_DATABASE", ch.get("database", "devops")
            ),
            clickhouse_user=os.getenv("TRACEPILOT_CLICKHOUSE_USER", ch.get("user", "devops_agent")),
            clickhouse_password=os.getenv(
                "TRACEPILOT_CLICKHOUSE_PASSWORD", ch.get("password", "devops_agent_readonly")
            ),
            timeout_seconds=float(ch.get("timeout_seconds", 15)),
            sync_minutes=int(os.getenv("TRACEPILOT_SYNC_MINUTES", sync.get("minutes", 120))),
            sync_bucket_seconds=int(sync.get("bucket_seconds", 300)),
            max_logs=int(sync.get("max_logs", 5000)),
            slow_request_ms=int(sync.get("slow_request_ms", 3000)),
            auto_scan_seconds=int(os.getenv("TRACEPILOT_AUTO_SCAN_SECONDS", "300")),
        )

    def catalog(self) -> dict[str, Any]:
        if not self.config_path.is_file():
            return {}
        return yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}

    def services(self) -> list[dict[str, Any]]:
        return list(self.catalog().get("services") or [])

    def service(self, name: str) -> dict[str, Any] | None:
        return next((s for s in self.services() if s.get("name") == name), None)


@dataclass(slots=True)
class Settings:
    root: Path = PROJECT_ROOT
    data_dir: Path = PROJECT_ROOT / "data"
    runs_dir: Path = PROJECT_ROOT / "runs"
    evals_dir: Path = PROJECT_ROOT / "evals"
    reports_dir: Path = PROJECT_ROOT / "eval_reports"
    config_dir: Path = PROJECT_ROOT / "config"
    db_path: Path = PROJECT_ROOT / "data" / "tracepilot.db"
    policy_path: Path = PROJECT_ROOT / "config" / "policy.yaml"
    pricing_path: Path = PROJECT_ROOT / "config" / "pricing.yaml"
    prompts_dir: Path = PROJECT_ROOT / "config" / "prompts"
    llm: LLMConfig = field(default_factory=LLMConfig)
    budget: BudgetConfig = field(default_factory=BudgetConfig)
    spring: SpringSettings = field(default_factory=SpringSettings)
    embedding_model: str = ""
    embedding_base_url: str = ""
    embedding_api_key: str = ""

    @classmethod
    def from_env(cls, root: Path | None = None) -> "Settings":
        load_dotenv((root or PROJECT_ROOT) / ".env")
        root = (root or PROJECT_ROOT).resolve()
        data_dir = Path(os.getenv("TRACEPILOT_DATA_DIR", root / "data"))
        runs_dir = Path(os.getenv("TRACEPILOT_RUNS_DIR", root / "runs"))
        provider = os.getenv("TRACEPILOT_PROVIDER", "deepseek").strip().lower()
        base_url = os.getenv("TRACEPILOT_BASE_URL", "").strip()
        if not base_url:
            base_url = "https://api.deepseek.com" if provider == "deepseek" else "https://api.openai.com/v1"
        model = os.getenv("TRACEPILOT_MODEL", "").strip() or (
            "deepseek-chat" if provider == "deepseek" else "gpt-4o-mini"
        )
        api_key = (
            os.getenv("TRACEPILOT_API_KEY", "").strip()
            or (os.getenv("DEEPSEEK_API_KEY", "").strip() if provider == "deepseek" else "")
            or os.getenv("OPENAI_API_KEY", "").strip()
        )
        budget = BudgetConfig(
            max_turns=int(os.getenv("TRACEPILOT_MAX_TURNS", "12")),
            max_context_tokens=int(os.getenv("TRACEPILOT_MAX_CONTEXT_TOKENS", "24000")),
            max_total_tokens=int(os.getenv("TRACEPILOT_MAX_TOTAL_TOKENS", "200000")),
            max_cost_usd=float(os.getenv("TRACEPILOT_MAX_COST_USD", "0.08")),
            max_seconds=float(os.getenv("TRACEPILOT_MAX_SECONDS", "240")),
        )
        return cls(
            root=root,
            data_dir=data_dir,
            runs_dir=runs_dir,
            evals_dir=root / "evals",
            reports_dir=root / "eval_reports",
            config_dir=root / "config",
            db_path=data_dir / "tracepilot.db",
            policy_path=root / "config" / "policy.yaml",
            pricing_path=root / "config" / "pricing.yaml",
            prompts_dir=root / "config" / "prompts",
            llm=LLMConfig(
                provider=provider,
                model=model,
                base_url=base_url,
                api_key=api_key,
                temperature=float(os.getenv("TRACEPILOT_TEMPERATURE", "0.1")),
                max_output_tokens=int(os.getenv("TRACEPILOT_MAX_OUTPUT_TOKENS", "4000")),
            ),
            spring=SpringSettings.load(root),
            budget=budget,
            embedding_model=os.getenv("TRACEPILOT_EMBEDDING_MODEL", "").strip(),
            embedding_base_url=os.getenv("TRACEPILOT_EMBEDDING_BASE_URL", "").strip(),
            embedding_api_key=os.getenv("TRACEPILOT_EMBEDDING_API_KEY", "").strip(),
        )

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.runs_dir, self.reports_dir):
            path.mkdir(parents=True, exist_ok=True)

    def prompt(self, name: str) -> str:
        path = self.prompts_dir / name
        if not path.is_file():
            raise FileNotFoundError(f"prompt not found: {path}")
        return path.read_text(encoding="utf-8")

    def pricing(self) -> dict[str, Any]:
        if not self.pricing_path.is_file():
            return {"models": {"default": {"input_per_mtok": 0.5, "output_per_mtok": 1.5,
                                           "cached_input_per_mtok": 0.1}}}
        return yaml.safe_load(self.pricing_path.read_text(encoding="utf-8")) or {}
