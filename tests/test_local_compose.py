"""Validate public development Compose mappings using only synthetic inputs."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest


DOCKER = Path(__file__).resolve().parents[1] / "docker"
CLI_ENV = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "COMSPEC", "PROGRAMFILES", "PROGRAMDATA",
           "TEMP", "TMP", "XDG_CONFIG_HOME")


@unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI is required; no daemon or containers are used")
class LocalComposeConfigTests(unittest.TestCase):
    def test_local_worker_receives_legacy_capabilities_for_an_explicit_api_mode(self):
        # Preserve CLI and plugin discovery without inheriting application credentials.
        env = {name: os.environ[name] for name in CLI_ENV if name in os.environ}
        env.update(POSTGRES_USER="blogapp", POSTGRES_PASSWORD="d" * 32,
                   REDIS_PASSWORD="r" * 32, JwtSettings__Secret="j" * 64,
                   ALLOWED_HOSTS="localhost", ADMIN_EMAIL="owner@ci.example.test", ADMIN_PASSWORD="p" * 24,
                   RABBITMQ_DEFAULT_USER="blogapp", RABBITMQ_DEFAULT_PASS="b" * 32,
                   PUBLIC_AUTHOR_NAME="Sample Author", AGENT_CONTENT_SERVICE_KEY="c" * 64,
                   AGENT_LLM_API_KEY="k" * 48, AGENT_LLM_MODEL="ci-selected-chat-model",
                   AGENT_LLM_API_MODE="chat_completions", AGENT_LLM_OUTPUT_TOKEN_PARAMETER="max_completion_tokens",
                   AGENT_LLM_SUPPORTS_TEMPERATURE="false", AGENT_LLM_STREAM_USAGE="false")
        result = subprocess.run(
            ["docker", "compose", "--env-file", str(DOCKER / ".env.example"),
             "-f", str(DOCKER / "docker-compose.yml"), "config", "--format", "json", "--no-path-resolution"],
            env=env, capture_output=True, text=True, check=True, timeout=30,
        )
        worker = json.loads(result.stdout)["services"]["ai-agent"]["environment"]
        self.assertEqual(worker["AGENT_LLM_MODEL"], "ci-selected-chat-model")
        self.assertEqual(worker["AGENT_LLM_API_MODE"], "chat_completions")
        self.assertEqual(worker["AGENT_LLM_OUTPUT_TOKEN_PARAMETER"], "max_completion_tokens")
        self.assertEqual(worker["AGENT_LLM_SUPPORTS_TEMPERATURE"], "false")
        self.assertEqual(worker["AGENT_LLM_STREAM_USAGE"], "false")


if __name__ == "__main__":
    unittest.main()
