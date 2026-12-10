from ....core.security import totp


class TotpService:
    @staticmethod
    def generate_secret() -> str:
        return totp.generate_secret()

    @staticmethod
    def verify(secret: str, code: str) -> bool:
        return totp.verify(secret, code)

    @staticmethod
    def provisioning_uri(secret: str, email: str, issuer: str) -> str:
        return totp.provisioning_uri(secret, email, issuer)
