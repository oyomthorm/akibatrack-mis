"""Load secrets from Vault / AWS SM at boot; fall back to env in dev."""

import os


def load_secrets(app):
    provider = app.config.get("SECRETS_PROVIDER", "env")
    if provider == "env":
        return

    if provider == "aws":
        import json

        import boto3

        sm = boto3.client("secretsmanager", region_name=os.getenv("AWS_REGION"))
        secret = sm.get_secret_value(SecretId=os.getenv("SECRETS_ARN"))
        data = json.loads(secret["SecretString"])
        for k, v in data.items():
            app.config[k] = v
        return

    if provider == "vault":
        import hvac

        client = hvac.Client(url=os.getenv("VAULT_ADDR"), token=os.getenv("VAULT_TOKEN"))
        data = client.secrets.kv.v2.read_secret_version(path=os.getenv("VAULT_PATH"))["data"][
            "data"
        ]
        for k, v in data.items():
            app.config[k] = v
        return

    app.logger.warning("Unknown SECRETS_PROVIDER=%s; ignoring", provider)
