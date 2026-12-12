"""Read server configuration from the environment."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ValidationError

DEFAULT_LLM_BASE_URL = "https://openrouter.ai/api/v1"


def validate_disjoint_paths(data_dir: Path, import_roots: list[Path]) -> None:
    """Keep every writer outside both the configured and repository legacy roots."""
    data_dir = data_dir.resolve()
    legacy_suffix = ("tasks", "translation", "data")
    if any(path.parts[-3:] == legacy_suffix for path in (data_dir, *data_dir.parents)):
        raise ValidationError("工作台数据目录与旧数据或导入根重叠。")
    parents = Path(__file__).resolve().parents
    repository_legacy_root = parents[min(3, len(parents)-1)] / "tasks" / "translation" / "data"
    for root in [*import_roots, repository_legacy_root]:
        root = root.resolve()
        if data_dir.is_relative_to(root) or root.is_relative_to(data_dir):
            raise ValidationError("工作台数据目录与旧数据或导入根重叠。")


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path("var/studio"))
    import_roots: list[Path] = field(default_factory=list)
    access_token: str = field(default="", repr=False)
    trusted_hosts: list[str] = field(default_factory=list)
    llm_base_url: str = DEFAULT_LLM_BASE_URL
    llm_model: str = ""
    llm_api_key: str = field(default="", repr=False)
    pixiv_refresh_token: str = field(default="", repr=False)
    fanbox_session_id: str = field(default="", repr=False)
    drive_folder_id: str = ""
    google_client_id: str = field(default="", repr=False)
    google_client_secret: str = field(default="", repr=False)
    google_refresh_token: str = field(default="", repr=False)
    google_access_token: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        try:
            self.data_dir = Path(self.data_dir).expanduser().resolve()
            self.import_roots = [Path(root).expanduser().absolute() for root in self.import_roots]
            validate_disjoint_paths(self.data_dir, self.import_roots)
        except (OSError, RuntimeError, TypeError, ValueError):
            raise ValidationError("工作台或导入根目录配置无效。") from None

    def require_access_token(self) -> None:
        if not self.access_token or any(not 33 <= ord(char) <= 126 for char in self.access_token):
            raise ValueError("请设置 STUDIO_ACCESS_TOKEN（仅使用可打印 ASCII，无空白）。")

    @classmethod
    def from_env(cls) -> "Settings":
        """Load the service's settings from STUDIO_* environment variables."""
        try:
            roots = json.loads(os.environ.get("STUDIO_IMPORT_ROOTS", "[]"))
        except (json.JSONDecodeError, RecursionError):
            raise ValidationError("STUDIO_IMPORT_ROOTS 必须是 JSON 路径数组。") from None
        if not isinstance(roots, list) or any(not isinstance(root, str) or not root.strip() for root in roots):
            raise ValidationError("STUDIO_IMPORT_ROOTS 必须是 JSON 路径数组。")
        token = os.environ.get("STUDIO_ACCESS_TOKEN", "")
        token_file = os.environ.get("STUDIO_ACCESS_TOKEN_FILE", "")
        if token_file:
            if token:
                raise ValidationError("请只配置 STUDIO_ACCESS_TOKEN 或 STUDIO_ACCESS_TOKEN_FILE。")
            try:
                with Path(token_file).open(encoding="utf-8") as stream:
                    token = stream.read(4097).strip()
                if not token or len(token) > 4096:
                    raise ValueError()
            except (OSError, ValueError, UnicodeError):
                raise ValidationError("无法读取 STUDIO_ACCESS_TOKEN_FILE。") from None
        return cls(
            data_dir=Path(os.environ.get("STUDIO_DATA_DIR", "var/studio")),
            import_roots=[Path(root) for root in roots],
            access_token=token,
            trusted_hosts=[
                host.strip() for host in os.environ.get("STUDIO_TRUSTED_HOSTS", "").split(",") if host.strip()
            ],
            llm_base_url=os.environ.get("STUDIO_LLM_BASE_URL", DEFAULT_LLM_BASE_URL),
            llm_model=os.environ.get("STUDIO_LLM_MODEL", ""),
            llm_api_key=os.environ.get("STUDIO_LLM_API_KEY", ""),
            pixiv_refresh_token=os.environ.get("STUDIO_PIXIV_REFRESH_TOKEN", ""),
            fanbox_session_id=os.environ.get("STUDIO_FANBOX_SESSION_ID", ""),
            drive_folder_id=os.environ.get("STUDIO_DRIVE_FOLDER_ID", ""),
            google_client_id=os.environ.get("STUDIO_GOOGLE_CLIENT_ID", ""),
            google_client_secret=os.environ.get("STUDIO_GOOGLE_CLIENT_SECRET", ""),
            google_refresh_token=os.environ.get("STUDIO_GOOGLE_REFRESH_TOKEN", ""),
            google_access_token=os.environ.get("STUDIO_GOOGLE_ACCESS_TOKEN", ""),
        )
