"""Validate the actual Compose wiring with nonsecret test values."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest


DEPLOY = Path(__file__).resolve().parents[1]
DOCKER = DEPLOY.parent / "docker"
spec = importlib.util.spec_from_file_location("preflight", DEPLOY / "preflight.py")
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)


@unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI is required; no daemon or containers are used")
class ComposeConfigTests(unittest.TestCase):
    def render_config(self, compose_file, env):
        result = subprocess.run(["docker", "compose", "--env-file", str(compose_file.parent / ".env.example"),
            "-f", str(compose_file), "config", "--format", "json", "--no-path-resolution"],
            env=env, capture_output=True, text=True, check=True, timeout=30)
        return json.loads(result.stdout)

    def test_actual_production_compose_satisfies_configuration_gate(self):
        env = dict(os.environ, DOMAIN="ci.example.test", IMAGE_REPOSITORY="validation/blog-app", RELEASE_TAG="ci-validation",
            POSTGRES_USER="blogapp_user", POSTGRES_DB="blogdb", POSTGRES_PASSWORD="d" * 32,
            REDIS_PASSWORD="r" * 32, JWT_SECRET="j" * 64, ADMIN_EMAIL="owner@ci.example.test", ADMIN_PASSWORD="p" * 24,
            AGENT_CONTENT_SERVICE_KEY="c" * 64, AGENT_LLM_API_KEY="k" * 48,
            AGENT_LLM_BASE_URL="https://api.openai.com/v1", AGENT_EMBEDDING_API_KEY="",
            RABBITMQ_BACKEND_PASSWORD="b" * 32, RABBITMQ_AGENT_PASSWORD="a" * 32, RABBITMQ_DECLARER_PASSWORD="t" * 32,
            AUTHOR_PROFILE_HOST_DIR="/opt/blogapp-private/author-profile", ALB_TRUSTED_CIDRS="10.0.1.0/24,10.0.2.0/24",
            AGENT_LLM_API_MODE="responses", AGENT_LLM_REASONING_EFFORT="low",
            AGENT_WEB_SEARCH_PROVIDER="openai", AGENT_MAX_WEB_SEARCH_CALLS="2",
            AGENT_WEB_SEARCH_URL="", AGENT_WEB_SEARCH_API_KEY="",
            API_IMAGE_DIGEST="sha256:" + "1" * 64, AGENT_IMAGE_DIGEST="sha256:" + "2" * 64,
            WEB_IMAGE_DIGEST="sha256:" + "3" * 64)
        env.pop("AGENT_LLM_MODEL", None)
        config = self.render_config(DEPLOY / "docker-compose.prod.yml", env)
        self.assertEqual(preflight.validate_config(config), [])
        services = config["services"]
        agent_image = f"validation/blog-app:agent-ci-validation@{env['AGENT_IMAGE_DIGEST']}"
        for name in ("ai-agent", "agent-migrate", "rabbitmq-definitions"):
            self.assertEqual(services[name]["image"], agent_image)
        self.assertEqual(services["api"]["image"], f"validation/blog-app:api-ci-validation@{env['API_IMAGE_DIGEST']}")
        self.assertEqual(services["frontend"]["image"], f"validation/blog-app:web-ci-validation@{env['WEB_IMAGE_DIGEST']}")
        worker = config["services"]["ai-agent"]["environment"]
        self.assertEqual(worker["AGENT_LLM_MODEL"], "gpt-6-luna")
        self.assertEqual(worker["AGENT_LLM_API_MODE"], "responses")
        self.assertEqual(worker["AGENT_LLM_REASONING_EFFORT"], "low")
        self.assertEqual(worker["AGENT_WEB_SEARCH_PROVIDER"], "openai")
        self.assertEqual(worker["AGENT_MAX_WEB_SEARCH_CALLS"], "2")
        env["AGENT_LLM_MODEL"] = ""
        config = self.render_config(DEPLOY / "docker-compose.prod.yml", env)
        self.assertEqual(preflight.validate_config(config), [])
        self.assertEqual(config["services"]["ai-agent"]["environment"]["AGENT_LLM_MODEL"], "")

    def test_local_worker_receives_legacy_capabilities_for_an_explicit_api_mode(self):
        env = dict(os.environ, POSTGRES_USER="blogapp", POSTGRES_PASSWORD="d" * 32,
            REDIS_PASSWORD="r" * 32, JwtSettings__Secret="j" * 64,
            ADMIN_EMAIL="owner@ci.example.test", ADMIN_PASSWORD="p" * 24,
            RABBITMQ_DEFAULT_USER="blogapp", RABBITMQ_DEFAULT_PASS="b" * 32,
            PUBLIC_AUTHOR_NAME="Sample Author", AGENT_CONTENT_SERVICE_KEY="c" * 64,
            AGENT_LLM_API_KEY="k" * 48, AGENT_LLM_MODEL="ci-selected-chat-model",
            AGENT_LLM_API_MODE="chat_completions", AGENT_LLM_OUTPUT_TOKEN_PARAMETER="max_completion_tokens",
            AGENT_LLM_SUPPORTS_TEMPERATURE="false", AGENT_LLM_STREAM_USAGE="false")
        config = self.render_config(DOCKER / "docker-compose.yml", env)
        worker = config["services"]["ai-agent"]["environment"]
        self.assertEqual(worker["AGENT_LLM_MODEL"], "ci-selected-chat-model")
        self.assertEqual(worker["AGENT_LLM_API_MODE"], "chat_completions")
        self.assertEqual(worker["AGENT_LLM_OUTPUT_TOKEN_PARAMETER"], "max_completion_tokens")
        self.assertEqual(worker["AGENT_LLM_SUPPORTS_TEMPERATURE"], "false")
        self.assertEqual(worker["AGENT_LLM_STREAM_USAGE"], "false")


if __name__ == "__main__":
    unittest.main()
