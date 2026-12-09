import os
import tomllib
from pathlib import Path

# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
CORE_DIR = PROJECT_ROOT / "core"
AGENT_DIR = PROJECT_ROOT / "agents"
UTILS_DIR = PROJECT_ROOT / "utils"
TESTS_DIR = PROJECT_ROOT / "tests"

APP_VERSION = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text())["project"]["version"]

# Model LLM base (local)
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:12434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "docker.io/ai/qwen2.5:latest")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.3"))
LLM_TOOL_TEMPERATURE = float(os.getenv("LLM_TOOL_TEMPERATURE", "0.0"))
OLLAMA_NUM_GPU = int(os.getenv("OLLAMA_NUM_GPU", "8"))
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "8192"))

# RAG
OLLAMA_EMBEDDINGS_MODEL = os.getenv("OLLAMA_EMBEDDINGS_MODEL", "docker.io/ai/embeddinggemma:latest")
PLAYBOOKS_DIR = PROJECT_ROOT / "playbooks"
CHROMA_DIR = PROJECT_ROOT / ".chroma"
CHROMA_COLLECTION = "playbooks"
PLAYBOOK_TOP_K = int(os.getenv("PLAYBOOK_TOP_K", "1"))
PLAYBOOK_MAX_DISTANCE = float(os.getenv("PLAYBOOK_MAX_DISTANCE", "0.82"))

# Command executor
COMMAND_TIMEOUT = int(os.getenv("COMMAND_TIMEOUT", "30"))
MAX_OUTPUT_LENGTH = int(os.getenv("MAX_OUTPUT_LENGTH", "5000"))
MAX_ERROR_LENGTH = int(os.getenv("MAX_ERROR_LENGTH", "1000"))

API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8000"))
API_MAX_SESSIONS = int(os.getenv("API_MAX_SESSIONS", "100"))

# Logs
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FORMAT = "%(asctime)s | %(name)s | %(levelname)s | %(message)s"

# Debug
DEBUG = os.getenv("DEBUG", "false").lower() == "true"

# Tracing
TRACING_ENABLED = os.getenv("TRACING_ENABLED", "false").lower() == "true"
PHOENIX_COLLECTOR_ENDPOINT = os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:6006")
PHOENIX_PROJECT_NAME = os.getenv("PHOENIX_PROJECT_NAME", "aiops-v2")
PHOENIX_API_KEY = os.getenv("PHOENIX_API_KEY")


def validate_config() -> bool:
    """validate config"""
    try:
        import requests

        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        if resp.status_code != 200:
            print(f"LLM respondeu com status {resp.status_code} em {OLLAMA_BASE_URL}")
            return False
        return True
    except Exception as e:
        print(f"Não foi possível conectar ao servidor de modelos em {OLLAMA_BASE_URL}: {e}")
        return False


def show_configs() -> None:
    """show configs"""
    print("\nCONFIGURAÇÕES")
    print(f"  LLM URL    : {OLLAMA_BASE_URL}")
    print(f"  Modelo     : {OLLAMA_MODEL}")
    print(f"  Contexto   : {OLLAMA_NUM_CTX} tokens")
    print(f"  Timeout    : {COMMAND_TIMEOUT}s")
    print(f"  Max output : {MAX_OUTPUT_LENGTH} chars")
    print(f"  Log level  : {LOG_LEVEL}")
    print(f"  Debug      : {DEBUG}")
    print(f"  Tracing    : {PHOENIX_COLLECTOR_ENDPOINT if TRACING_ENABLED else 'desligado'}\n")
