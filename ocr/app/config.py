from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from typing import Literal


class Settings(BaseSettings):
    max_file_size_mb: int = 8
    max_pdf_size_mb: int = 16
    api_key: str = ""

    # More flexible image quality requirements
    min_image_width: int = 250
    min_image_height: int = 150
    min_blur_score: float = 25.0
    min_brightness: float = 25.0
    max_brightness: float = 245.0

    # OCR and comparison settings
    min_ocr_confidence: float = 0.55
    # Full-precision CPU inference; these control execution, not model quality.
    ocr_enable_mkldnn: bool = True
    ocr_cpu_threads: int = Field(default=6, ge=1, le=64)
    min_name_similarity: float = 75.0
    manual_review_name_score: float = 60.0

    # Explicit selection; a broken ONNX package never falls back to heuristics.
    visual_backend: Literal["onnx", "opencv_crossout"] = "onnx"
    # Local visual model package. Missing/invalid assets never permit approval.
    visual_manifest_path: str = ""
    visual_threads: int = Field(default=2, ge=1, le=8)
    visual_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    visual_tile_size: int = Field(default=1024, ge=256, le=2048)
    visual_max_tiles: int = Field(default=32, ge=1, le=128)
    # OpenCV external-signature references are independent of ONNX model assets.
    signature_reference_manifest_path: str = ""
    signature_timeout_seconds: float = Field(default=10., gt=0, le=60)

    # CORS settings
    allowed_origins: str = (
        "http://localhost:5173,"
        "http://localhost:3000,"
        "http://localhost:8000,"
        "http://127.0.0.1:8001"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def max_pdf_size_bytes(self) -> int:
        return self.max_pdf_size_mb * 1024 * 1024

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.allowed_origins.split(",")
            if origin.strip()
        ]


settings = Settings()
