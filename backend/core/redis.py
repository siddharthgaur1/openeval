import redis

from core.config import settings

# The connect timeout keeps requests from hanging when the Redis host has stopped answering.
redis_client = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=2)


def redis_problem() -> str | None:
    """None if Redis answers, otherwise a short reason that is safe to show publicly."""
    try:
        redis_client.ping()
    except redis.AuthenticationError:
        return "password refused"
    except redis.TimeoutError:
        return "no answer in time"
    except redis.RedisError as exc:
        # The message can hold the host name, so it never leaves here.
        return "host name not found" if "Name or service not known" in str(exc) else "cannot connect"
    return None


def progress_channel(eval_run_id: str) -> str:
    return f"eval-progress:{eval_run_id}"


def publish_progress(eval_run_id: str, payload: dict) -> None:
    import json

    redis_client.publish(progress_channel(eval_run_id), json.dumps(payload))
