"""应用配置（环境变量优先）。"""
import os


class Settings:
    # 知识库 RAG 服务（你的 rag-app 容器）
    RAG_BASE_URL: str = os.getenv("RAG_BASE_URL", "http://127.0.0.1:8001")
    RAG_TIMEOUT: float = float(os.getenv("RAG_TIMEOUT", "60"))

    # 服务自身
    HOST: str = os.getenv("HOST", "127.0.0.1")
    PORT: int = int(os.getenv("PORT", "8010"))


settings = Settings()
