"""Validate rendered Compose JSON without printing secrets or executing .env files.

Usage: docker compose --env-file .env -f docker-compose.prod.yml config --format json
       | python3 preflight.py [--config-only]
"""

from __future__ import annotations

import argparse
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path, PurePosixPath


RELEASE_COMPONENTS = {"api": "api", "ai-agent": "agent", "frontend": "web"}
RELEASE_TAG_PATTERN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,121}")
IMAGE_DIGEST_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")


def validate_release_manifest(config: dict, manifest: object) -> list[str]:
    """Compare rendered refs with the manifest from the reviewed publication run."""
    if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] != 1):
        return ["Release manifest must use schema version 1"]
    revision = manifest.get("revision")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        return ["Release manifest must identify the verified source revision"]
    release_tag = manifest.get("release_tag")
    images = manifest.get("images")
    if (not isinstance(release_tag, str) or release_tag == "latest"
            or not RELEASE_TAG_PATTERN.fullmatch(release_tag)
            or not isinstance(images, dict) or set(images) != set(RELEASE_COMPONENTS.values())):
        return ["Release manifest must contain a release tag and all three verified image references"]

    services = config.get("services", {})
    errors = []
    for service, component in RELEASE_COMPONENTS.items():
        configured = str(services.get(service, {}).get("image") or "")
        image_tag = configured.partition("@")[0].rpartition(":")[2]
        if configured != images[component] or image_tag != f"{component}-{release_tag}":
            errors.append(f"{service} image must match the verified release manifest")
    return errors


def validate_proxy_boundary(config: dict) -> list[str]:
    errors = []
    services = config.get("services", {})
    api = services.get("api", {})
    edge = services.get("nginx", {})
    generator = services.get("edge-config", {})
    try:
        spec = importlib.util.spec_from_file_location("edge_trust", Path(__file__).with_name("edge_proxy_config.py"))
        if spec is None or spec.loader is None:
            raise ValueError("Edge trust generator is unavailable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.trusted_networks(str(generator.get("environment", {}).get("ALB_TRUSTED_CIDRS", "")))
    except (ValueError, ImportError, OSError):
        errors.append("Configure explicit narrow ALB subnet CIDRs for the edge trust generator")
    if generator.get("network_mode") != "none":
        errors.append("The edge trust generator must not have network access")

    def network_names(service: dict) -> set[str]:
        networks = service.get("networks", {})
        return set(networks) if isinstance(networks, (dict, list)) else set()

    try:
        network = config.get("networks", {}).get("proxy-api", {})
        subnet = ipaddress.ip_network(network["ipam"]["config"][0]["subnet"], strict=True)
        nginx_ip = ipaddress.ip_address(edge["networks"]["proxy-api"]["ipv4_address"])
        api_ip = ipaddress.ip_address(api["networks"]["proxy-api"]["ipv4_address"])
        reserved = {subnet.network_address, subnet.broadcast_address, subnet.network_address + 1}
        if (network.get("internal") is not True or subnet.version != 4 or not subnet.is_private
                or subnet.is_loopback or subnet.is_link_local or not 24 <= subnet.prefixlen <= 29
                or nginx_ip not in subnet or api_ip not in subnet or nginx_ip == api_ip
                or nginx_ip in reserved or api_ip in reserved):
            raise ValueError("Invalid dedicated proxy network")
        settings = api.get("environment", {})
        peers = {key: value for key, value in settings.items() if key.startswith("ForwardedHeaders__KnownProxies__")}
        if (str(settings.get("ForwardedHeaders__Enabled", "")).lower() != "true"
                or peers != {"ForwardedHeaders__KnownProxies__0": str(nginx_ip)}):
            errors.append("The API must trust exactly the dedicated Nginx proxy address")
    except (ValueError, KeyError, IndexError, TypeError):
        errors.append("Configure the isolated internal Nginx-to-API network and distinct static peer addresses")
    if network_names(edge) != {"proxy-api", "proxy-web"}:
        errors.append("Nginx must be isolated from the shared application network")
    if any("proxy-api" in network_names(service) for name, service in services.items() if name not in {"api", "nginx"}):
        errors.append("Only Nginx and API may join the trusted proxy network")
    for name, target, writable in (("nginx", "/etc/nginx/trusted", False), ("edge-config", "/edge-config", True)):
        mounts = [mount for mount in services.get(name, {}).get("volumes", [])
                  if isinstance(mount, dict) and mount.get("target") == target]
        if len(mounts) != 1 or mounts[0].get("type") != "volume" or bool(mounts[0].get("read_only")) != (not writable):
            errors.append("Edge trust configuration must be generated once and mounted read-only by Nginx")
    edge_mounts = services.get("nginx", {}).get("volumes", [])
    generated_mounts = services.get("edge-config", {}).get("volumes", [])
    sources = [mount.get("source") for mount in [*edge_mounts, *generated_mounts]
               if isinstance(mount, dict) and mount.get("target") in {"/etc/nginx/trusted", "/edge-config"}]
    if len(sources) != 2 or sources[0] != sources[1]:
        errors.append("Nginx and the generator must use the same edge trust configuration volume")
    return errors


def profile_mount(config: dict) -> tuple[str, list[str]]:
    """Require the same private, read-only Linux host bundle for both runtimes."""
    errors = []
    sources = []
    for service, target in (("api", "/app/content/author-profile"),
                            ("ai-agent", "/srv/content/author-profile")):
        mounts = [volume for volume in config.get("services", {}).get(service, {}).get("volumes", [])
                  if isinstance(volume, dict) and volume.get("target") == target]
        if len(mounts) != 1:
            errors.append(f"{service} requires exactly one private author-profile bind mount")
            continue
        mount = mounts[0]
        source = str(mount.get("source") or "")
        path = PurePosixPath(source)
        bind = mount.get("bind")
        if (mount.get("type") != "bind" or not mount.get("read_only")
                or not isinstance(bind, dict) or bind.get("create_host_path") is not False
                or not path.is_absolute() or source == "/" or ".." in path.parts
                or "\\" in source):
            errors.append(f"{service} author profile must use an explicit existing absolute Linux host path with a read-only bind")
        sources.append(source)
    if len(sources) == 2 and sources[0] != sources[1]:
        errors.append("API and worker must mount the same private author-profile host directory")
    return (sources[0] if len(sources) == 2 and sources[0] == sources[1] else ""), errors


def validate_private_profile(directory: str) -> list[str]:
    """Use the shared source/hash validator; report permission errors without PII."""
    path = Path(directory)
    if not directory or not path.is_dir():
        return ["Install the approved private author-profile bundle before applying"]
    spec = importlib.util.spec_from_file_location(
        "blogapp_profile_bundle_validator", Path(__file__).with_name("profile_bundle.py"))
    if spec is None or spec.loader is None:
        return ["The shared production author-profile validator is missing"]
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        errors = list(module.validate_bundle(path, require_production=True))
    except (ImportError, OSError):
        return ["The production author-profile validator or bundle cannot be read"]
    if errors:
        return errors
    for relative in (".", "source", "manifest.json", "profile.json", "source/author-profile.source.md"):
        item = path / relative
        try:
            mode = item.stat()
        except OSError:
            return ["Required private author-profile files must be readable"]
        permissions = stat.S_IMODE(mode.st_mode)
        required = 5 if item.is_dir() else 4
        granted = ((permissions >> 6) & 7 if mode.st_uid == 1001 else
                   (permissions >> 3) & 7 if mode.st_gid == 1001 else permissions & 7)
        if granted & required != required:
            return ["The private author-profile bundle must be readable by container UID/GID 1001"]
        if permissions & 7:
            return ["Private author-profile files/directories must not grant access to other host users"]
    return []


def validate_config(config: dict) -> list[str]:
    errors: list[str] = []
    services = config.get("services", {})
    required_services = {"edge-config", "postgres", "redis", "rabbitmq", "rabbitmq-definitions",
                         "agent-migrate", "api", "ai-agent", "frontend", "nginx"}
    if not required_services.issubset(services):
        return ["Compose must contain the complete API, worker, migration, broker and frontend stack"]
    api = services["api"].get("environment", {})
    agent = services["ai-agent"].get("environment", {})
    broker = services["rabbitmq-definitions"].get("environment", {})
    postgres = services["postgres"].get("environment", {})
    redis = services["redis"].get("environment", {})
    required = [
        (api, "JwtSettings__Secret", 64),
        (api, "AdminUser__Password", 12),
        (api, "AgentService__InternalApiKey", 32),
        (postgres, "POSTGRES_PASSWORD", 24),
        (redis, "REDISCLI_AUTH", 24),
        (agent, "AGENT_LLM_API_KEY", 16),
        *[(broker, key, 24) for key in ("RABBITMQ_BACKEND_PASSWORD",
                                       "RABBITMQ_AGENT_PASSWORD", "RABBITMQ_DECLARER_PASSWORD")],
    ]
    for env, key, minimum in required:
        value = str(env.get(key) or "").strip()
        if len(value) < minimum or re.search(r"change.?me|your[-_ ]|placeholder|example|<.*>", value, re.I):
            errors.append(f"{key} must be configured with a secret of at least {minimum} characters")
    if len({broker.get(key) for key in broker}) != 3:
        errors.append("Broker roles must have three different passwords")
    if re.search(r'[;"\r\n]', str(postgres.get("POSTGRES_PASSWORD", ""))):
        errors.append("POSTGRES_PASSWORD must not contain connection-string separators; use a random hex secret")
    if re.search(r'[,\r\n]', str(redis.get("REDISCLI_AUTH", ""))):
        errors.append("REDIS_PASSWORD must not contain connection-string separators; use a random hex secret")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(postgres.get("POSTGRES_USER", ""))):
        errors.append("POSTGRES_USER must be a simple PostgreSQL role name")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(postgres.get("POSTGRES_DB", ""))):
        errors.append("POSTGRES_DB must be a simple database name")
    if "@" not in str(api.get("AdminUser__Email", "")):
        errors.append("ADMIN_EMAIL must be configured")
    domain = str(services["nginx"].get("environment", {}).get("DOMAIN", ""))
    if not re.fullmatch(r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}", domain):
        errors.append("DOMAIN must be a public DNS name without scheme, path or port")
    base_url = str(agent.get("AGENT_LLM_BASE_URL") or "").strip().rstrip("/")
    uses_openai = base_url in {"", "https://api.openai.com/v1"}
    if not uses_openai and not str(agent.get("AGENT_LLM_MODEL") or "").strip():
        errors.append("AGENT_LLM_MODEL must be selected explicitly for an external LLM endpoint")
    api_mode = str(agent.get("AGENT_LLM_API_MODE") or "").strip()
    if api_mode and api_mode not in {"responses", "chat_completions"}:
        errors.append("AGENT_LLM_API_MODE must be responses or chat_completions")
    search_provider = str(agent.get("AGENT_WEB_SEARCH_PROVIDER") or "").strip().lower()
    if search_provider not in {"", "openai"}:
        errors.append("AGENT_WEB_SEARCH_PROVIDER must be empty or openai")
    if search_provider == "openai":
        if not uses_openai:
            errors.append("OpenAI web search requires the official AGENT_LLM_BASE_URL")
        for key in ("AGENT_WEB_SEARCH_URL", "AGENT_WEB_SEARCH_API_KEY"):
            if str(agent.get(key) or "").strip():
                errors.append(f"Leave {key} empty when AGENT_WEB_SEARCH_PROVIDER is openai")
    search_calls = str(agent.get("AGENT_MAX_WEB_SEARCH_CALLS") or "").strip()
    if search_calls and not re.fullmatch(r"[0-9]+", search_calls):
        errors.append("AGENT_MAX_WEB_SEARCH_CALLS must be a non-negative integer")
    output_token_parameter = str(agent.get("AGENT_LLM_OUTPUT_TOKEN_PARAMETER") or "").strip()
    if output_token_parameter and output_token_parameter not in {"max_tokens", "max_completion_tokens"}:
        errors.append("AGENT_LLM_OUTPUT_TOKEN_PARAMETER must be max_tokens or max_completion_tokens")
    for key in ("AGENT_LLM_SUPPORTS_TEMPERATURE", "AGENT_LLM_STREAM_USAGE"):
        flag = str(agent.get(key) or "").strip().lower()
        if flag and flag not in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
            errors.append(f"{key} must use a supported boolean value")
    reasoning_effort = str(agent.get("AGENT_LLM_REASONING_EFFORT") or "").strip()
    if reasoning_effort and reasoning_effort not in {"none", "minimal", "low", "medium", "high", "xhigh", "max"}:
        errors.append("AGENT_LLM_REASONING_EFFORT must use a supported effort value")
    if agent.get("AGENT_EMBEDDING_MODEL") != "text-embedding-3-small" or str(agent.get("AGENT_EMBEDDING_DIMENSIONS")) != "1536":
        errors.append("Embedding model must be text-embedding-3-small with 1536 dimensions")
    embedding_key = str(agent.get("AGENT_EMBEDDING_API_KEY") or "").strip()
    embedding_url = str(agent.get("AGENT_EMBEDDING_BASE_URL") or "").strip().rstrip("/")
    uses_openai_embeddings = embedding_url in {"", "https://api.openai.com/v1"}
    if embedding_key and (len(embedding_key) < 16 or re.search(r"change.?me|placeholder|your[-_ ]", embedding_key, re.I)):
        errors.append("AGENT_EMBEDDING_API_KEY must be a valid secret when supplied")
    if not embedding_key and (not uses_openai or not uses_openai_embeddings):
        errors.append("A custom generation or embedding endpoint requires AGENT_EMBEDDING_API_KEY")
    if agent.get("AGENT_CONTENT_BASE_URL") != "http://api:8080/api/v1":
        errors.append("Agent internal content URL must target the API service")
    if agent.get("AGENT_CONTENT_SERVICE_KEY") != api.get("AgentService__InternalApiKey"):
        errors.append("Agent and API internal authentication keys must match")
    if str(agent.get("AGENT_TOPOLOGY_DECLARE", "")).lower() not in ("false", "0"):
        errors.append("The production worker must not declare broker topology")
    releases = set()
    for name, component in RELEASE_COMPONENTS.items():
        image = str(services[name].get("image", ""))
        tagged_image, _, digest = image.partition("@")
        repository, _, component_tag = tagged_image.rpartition(":")
        prefix = f"{component}-"
        release_tag = component_tag.removeprefix(prefix)
        if (not repository or not component_tag.startswith(prefix) or release_tag == "latest"
                or not RELEASE_TAG_PATTERN.fullmatch(release_tag) or not IMAGE_DIGEST_PATTERN.fullmatch(digest)):
            errors.append(f"{name} image must use a release-specific {prefix} tag and a SHA-256 registry digest")
        else:
            releases.add((repository, release_tag))
    if len(releases) > 1:
        errors.append("API, frontend and worker images must use the same repository and release tag")
    if services["agent-migrate"].get("image") != services["ai-agent"].get("image"):
        errors.append("Migrations and worker must use the same image")
    if services["rabbitmq-definitions"].get("image") != services["ai-agent"].get("image"):
        errors.append("RabbitMQ role bootstrap and worker must use the same image")
    _, mount_errors = profile_mount(config)
    errors.extend(mount_errors)
    errors.extend(validate_proxy_boundary(config))
    return errors


def validate_host(config: dict) -> list[str]:
    errors = []
    if not sys.platform.startswith("linux"):
        return ["Production host preflight must run on Linux; use --config-only for static validation"]
    try:
        manifest = json.loads(Path(__file__).with_name("release-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        errors.append("Install release-manifest.json from the verified publication run beside deploy.sh")
    else:
        errors.extend(validate_release_manifest(config, manifest))
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        memory[key] = int(value.strip().split()[0]) * 1024
    mib = 1024 * 1024
    ram, swap = memory["MemTotal"], memory["SwapTotal"]
    if ram < 850 * mib:
        errors.append("Host requires at least 850 MiB usable RAM")
    if ram < 1536 * mib and swap < 2048 * mib:
        errors.append("A t3.micro class host requires at least 2 GiB configured swap on encrypted EBS")
    if ram + swap < 2800 * mib:
        errors.append("Host requires at least 2800 MiB combined RAM and swap")
    root = Path(os.environ.get("DEPLOY_DOCKER_ROOT", "/var/lib/docker"))
    while not root.exists():
        root = root.parent
    if shutil.disk_usage(root).free < 5 * 1024**3:
        errors.append("Docker filesystem requires at least 5 GiB free space before pulling release images")
    for name in ("uploads", "keys"):
        folder = Path(__file__).resolve().parent / name
        if not folder.is_dir() or folder.stat().st_uid != 1001 or folder.stat().st_gid != 1001:
            errors.append(f"Prepare deploy/{name} owned by container UID:GID 1001:1001 before applying")
    source, mount_errors = profile_mount(config)
    if not mount_errors:
        errors.extend(validate_private_profile(source))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-only", action="store_true")
    args = parser.parse_args()
    try:
        config = json.load(sys.stdin)
    except (ValueError, TypeError):
        print("Preflight failed: no valid rendered Compose JSON received", file=sys.stderr)
        return 1
    errors = validate_config(config)
    if not args.config_only:
        errors.extend(validate_host(config))
    for error in errors:
        print(f"Preflight failed: {error}", file=sys.stderr)
    if errors:
        return 1
    print("Preflight passed (configuration only)." if args.config_only else
          "Preflight passed; memory limits require observation under the actual workload.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
