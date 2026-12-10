import json
import logging
import sys


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        # Attach request context if present
        try:
            from flask import g, has_request_context

            if has_request_context():
                payload["request_id"] = getattr(g, "request_id", None)
                payload["path"] = getattr(g, "path", None)
                tenant = getattr(g, "tenant", None)
                if tenant:
                    payload["tenant_id"] = tenant.id
                    payload["tenant_slug"] = tenant.slug
        except Exception:
            pass

        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(app):
    level = getattr(logging, app.config.get("LOG_LEVEL", "INFO"), logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    if app.config.get("FLASK_ENV") == "prod":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    app.logger.handlers = [handler]
    app.logger.setLevel(level)
