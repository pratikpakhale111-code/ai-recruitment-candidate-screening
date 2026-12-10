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


def structured_call(model, schema, prompt: str, *, method: str = "function_calling"):
    payload = json.dumps([settings.llm_provider, settings.llm_model, method, schema.model_json_schema(), prompt],
                         sort_keys=True).encode()
    key = "shortlist:v1:" + hashlib.sha256(payload).hexdigest()
    cached = _call("get", key)
    if cached:
        try:
            return schema.model_validate_json(cached)
        except ValueError:
            pass
    answer = model.with_structured_output(schema, method=method).invoke(prompt)
    _call("setex", key, TTL, answer.model_dump_json())
    return answer
