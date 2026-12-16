"""Cache structured model responses. Always re-run source validation and scoring."""
import hashlib
import json
import time
from functools import lru_cache

from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

from app.settings import settings

TTL = 900
_retry_at = 0.0


@lru_cache(maxsize=1)
def client(url: str):
    return Redis.from_url(url, socket_connect_timeout=5, socket_timeout=4,
                          retry=Retry(NoBackoff(), 0))


def _call(method, *args):
    global _retry_at
    if not settings.redis_url or time.monotonic() < _retry_at:
        return None
    try:
        return getattr(client(settings.redis_url), method)(*args)
    except (RedisError, OSError, ValueError):
        _retry_at = time.monotonic() + 30
        return None


def cache_available():
    return bool(_call("ping"))


def _key(scope: str) -> str:
    namespace = f"{settings.environment}:{settings.database_url}:{scope}"
    return "shortlist:v2:" + hashlib.sha256(namespace.encode()).hexdigest()


def invalidate(scopes: list[str]) -> bool:
    """Delete only this workspace's affected records after the database commits."""
    if not settings.redis_url:
        return True
    for offset in range(0, len(scopes), 200):
        if _call("delete", *map(_key, scopes[offset:offset + 200])) is None:
            return False
    return True


def structured_call(model, schema, prompt: str, *, method: str = "function_calling", scope: str | None = None):
    payload = json.dumps([settings.llm_provider, settings.llm_model, method, schema.model_json_schema(), prompt],
                         sort_keys=True).encode()
    # One replaceable slot per record and stage. Validate the prompt even if an ID is reused.
    digest = hashlib.sha256(payload).hexdigest()
    key = _key(scope or digest)
    cached = _call("get", key)
    if cached:
        try:
            saved_digest, answer_json = json.loads(cached)
            if saved_digest == digest:
                return schema.model_validate_json(answer_json)
        except (TypeError, ValueError):
            pass
    answer = model.with_structured_output(schema, method=method).invoke(prompt)
    _call("setex", key, TTL, json.dumps([digest, answer.model_dump_json()]))
    return answer
