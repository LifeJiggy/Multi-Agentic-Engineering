#!/usr/bin/env python3
"""Project setup script for the Multi-Agent Engineering System.

Handles environment validation, dependency installation, database
initialization, and seed data loading. Designed to be idempotent —
safe to run multiple times.

Usage:
    python scripts/setup.py
    python scripts/setup.py --skip-deps
    python scripts/setup.py --env production
    python scripts/setup.py --seed
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent
REQUIRED_PYTHON = (3, 10)
REQUIRED_DIRS = [
    ROOT_DIR / "configs",
    ROOT_DIR / "data" / "seeds",
    ROOT_DIR / "data" / "examples",
    ROOT_DIR / "data" / "benchmarks",
    ROOT_DIR / "logs",
    ROOT_DIR / "eval_results",
    ROOT_DIR / "checkpoints",
]

OPTIONAL_ENV_VARS = {
    "ANTHROPIC_API_KEY": "Anthropic API key for Claude models",
    "OPENAI_API_KEY": "OpenAI API key for GPT models",
    "GOOGLE_API_KEY": "Google API key for Gemini models",
    "MISTRAL_API_KEY": "Mistral AI API key",
    "TOGETHER_API_KEY": "Together AI API key",
    "DEEPSEEK_API_KEY": "DeepSeek API key",
    "QWEN_API_KEY": "Alibaba Qwen API key",
    "COHERE_API_KEY": "Cohere API key",
    "XAI_API_KEY": "xAI (Grok) API key",
    "OLLAMA_BASE_URL": "Ollama server URL (default: http://localhost:11434)",
    "DATABASE_URL": "PostgreSQL connection URL",
    "REDIS_URL": "Redis connection URL",
    "VECTOR_DB_URL": "Vector database connection URL",
    "APP_ENV": "Application environment (development/staging/production)",
    "LOG_LEVEL": "Logging level (DEBUG/INFO/WARNING/ERROR)",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def log(msg: str, level: str = "INFO") -> None:
    """Print a formatted log message."""
    prefix = {"INFO": "+", "WARN": "!", "ERROR": "x", "OK": "v"}.get(level, "-")
    print(f"  [{prefix}] {msg}")


def check_python_version() -> bool:
    """Verify the Python version meets the minimum requirement."""
    current = sys.version_info[:2]
    required = REQUIRED_PYTHON
    if current >= required:
        log(f"Python {current[0]}.{current[1]} (>= {required[0]}.{required[1]} required)")
        return True
    log(f"Python {current[0]}.{current[1]} is too old. Need >= {required[0]}.{required[1]}", "ERROR")
    return False


def install_dependencies(dev: bool = False) -> bool:
    """Install project dependencies via pip."""
    log("Installing dependencies...")
    cmd = [sys.executable, "-m", "pip", "install", "-e", str(ROOT_DIR)]
    if dev:
        cmd[2] = "-e"  # editable install already includes dev deps
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT_DIR))
        if result.returncode != 0:
            log(f"pip install failed:\n{result.stderr}", "ERROR")
            return False
        log("Dependencies installed successfully")
        return True
    except FileNotFoundError:
        log("pip not found. Ensure pip is installed.", "ERROR")
        return False


def validate_environment(check_optional: bool = True) -> List[str]:
    """Validate environment variables. Returns list of missing vars."""
    missing: List[str] = []

    # Check .env file exists
    env_file = ROOT_DIR / ".env"
    if env_file.exists():
        log(f".env file found: {env_file}")
    else:
        log(".env file not found (copy .env.example to .env)", "WARN")
        missing.append(".env")

    # Check optional env vars
    if check_optional:
        for var, desc in OPTIONAL_ENV_VARS.items():
            value = os.environ.get(var)
            if value:
                log(f"{var}: set")
            else:
                log(f"{var}: not set ({desc})", "WARN")

    return missing


def ensure_directories() -> None:
    """Create required directories if they don't exist."""
    log("Creating required directories...")
    for directory in REQUIRED_DIRS:
        directory.mkdir(parents=True, exist_ok=True)
        log(f"  {directory.relative_to(ROOT_DIR)}/")


def init_database() -> bool:
    """Initialize the database (SQLite for development)."""
    log("Initializing database...")
    db_path = ROOT_DIR / "data" / "mae.db"
    try:
        import sqlite3

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        # Create core tables
        cursor.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                status TEXT DEFAULT 'active',
                metadata TEXT DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS eval_runs (
                run_id TEXT PRIMARY KEY,
                session_id TEXT,
                benchmark_name TEXT,
                status TEXT DEFAULT 'pending',
                results TEXT DEFAULT '{}',
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );

            CREATE TABLE IF NOT EXISTS checkpoints (
                checkpoint_id TEXT PRIMARY KEY,
                session_id TEXT,
                agent_id TEXT,
                step INTEGER,
                state TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );

            CREATE TABLE IF NOT EXISTS baselines (
                baseline_id TEXT PRIMARY KEY,
                benchmark_name TEXT,
                scores TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_active INTEGER DEFAULT 1
            );
        """)

        conn.commit()
        conn.close()
        log(f"Database initialized: {db_path.relative_to(ROOT_DIR)}")
        return True
    except Exception as e:
        log(f"Database init failed: {e}", "ERROR")
        return False


def load_seed_data() -> bool:
    """Load seed data from data/seeds/ into the database."""
    log("Loading seed data...")
    seed_dir = ROOT_DIR / "data" / "seeds"
    seed_files = list(seed_dir.glob("*.yaml")) + list(seed_dir.glob("*.json"))

    if not seed_files:
        log("No seed files found (data/seeds/ is empty)", "WARN")
        return True

    try:
        import json
        import yaml

        db_path = ROOT_DIR / "data" / "mae.db"
        import sqlite3

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        for seed_file in seed_files:
            content = seed_file.read_text(encoding="utf-8")
            if seed_file.suffix == ".yaml":
                data = yaml.safe_load(content)
            else:
                data = json.loads(content)

            log(f"  Loaded: {seed_file.name} ({type(data).__name__})")
        conn.close()
        return True
    except Exception as e:
        log(f"Seed data loading failed: {e}", "ERROR")
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Setup the Multi-Agent Engineering System"
    )
    parser.add_argument(
        "--skip-deps", action="store_true", help="Skip dependency installation"
    )
    parser.add_argument(
        "--skip-db", action="store_true", help="Skip database initialization"
    )
    parser.add_argument(
        "--seed", action="store_true", help="Load seed data after setup"
    )
    parser.add_argument(
        "--env",
        default="development",
        choices=["development", "staging", "production"],
        help="Target environment (default: development)",
    )
    parser.add_argument(
        "--no-optional", action="store_true", help="Skip optional env var checks"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    print("\n=== Multi-Agent Engineering System — Setup ===\n")

    # Step 1: Python version
    print("--- Python Version ---")
    if not check_python_version():
        return 1

    # Step 2: Set environment
    os.environ["APP_ENV"] = args.env
    log(f"Environment: {args.env}")

    # Step 3: Dependencies
    print("\n--- Dependencies ---")
    if not args.skip_deps:
        if not install_dependencies(dev=True):
            return 1
    else:
        log("Skipping dependency installation")

    # Step 4: Directories
    print("\n--- Directories ---")
    ensure_directories()

    # Step 5: Environment validation
    print("\n--- Environment Variables ---")
    validate_environment(check_optional=not args.no_optional)

    # Step 6: Database
    print("\n--- Database ---")
    if not args.skip_db:
        if not init_database():
            return 1

    # Step 7: Seed data
    if args.seed:
        print("\n--- Seed Data ---")
        if not load_seed_data():
            return 1

    print("\n=== Setup Complete ===\n")
    print("Next steps:")
    print("  1. Copy .env.example to .env and fill in your API keys")
    print("  2. Run: python -m src.server.app")
    print("  3. Run benchmarks: python scripts/benchmark.py --help")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
