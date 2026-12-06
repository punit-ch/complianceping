"""Email provider abstraction with test mode support."""

import logging
import smtplib
from abc import ABC, abstractmethod
from email.message import EmailMessage as StdLibEmailMessage
from typing import TYPE_CHECKING

from app.core.config import get_settings
from app.schemas.reminder import EmailMessage as SchemaEmailMessage
from app.schemas.reminder import EmailSendResult

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class EmailProvider(ABC):
    """Abstract email provider interface."""

    @abstractmethod
    def send(self, message: SchemaEmailMessage) -> EmailSendResult:
        """Send an email message."""
        ...


class ConsoleEmailProvider(EmailProvider):
    """Prints emails to stdout for development."""

    def send(self, message: SchemaEmailMessage) -> EmailSendResult:
        print(f"\n{'=' * 60}")
        print(f"TO: {message.to}")
        print(f"SUBJECT: {message.subject}")
        print(f"HTML BODY:\n{message.html_body}")
        if message.text_body:
            print(f"TEXT BODY:\n{message.text_body}")
        print(f"{'=' * 60}\n")
        return EmailSendResult(success=True, message_id="console-dev")


class TestEmailProvider(EmailProvider):
    """Redirects all emails to a test address."""

    def __init__(self, test_recipient: str, underlying: EmailProvider):
        self.test_recipient = test_recipient
        self.underlying = underlying

    def send(self, message: SchemaEmailMessage) -> EmailSendResult:
        # Modify message to show original recipient
        test_message = SchemaEmailMessage(
            to=self.test_recipient,
            subject=f"[TEST for {message.to}] {message.subject}",
            html_body=(
                f"<p><strong>Original recipient:</strong> {message.to}</p>"
                f"<hr>{message.html_body}"
            ),
            text_body=(
                f"Original recipient: {message.to}\n"
                f"---\n{message.text_body or ''}"
            ),
        )
        logger.info(f"Test mode: redirecting email for {message.to} to {self.test_recipient}")
        return self.underlying.send(test_message)


class SMTPEmailProvider(EmailProvider):
    """SMTP email provider."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str | None,
        password: str | None,
        use_tls: bool,
        from_address: str,
    ):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.from_address = from_address

    def send(self, message: SchemaEmailMessage) -> EmailSendResult:
        try:
            msg = StdLibEmailMessage()
            msg["From"] = self.from_address
            msg["To"] = message.to
            msg["Subject"] = message.subject
            msg.set_content(message.text_body or message.html_body, subtype="html")

            with smtplib.SMTP(self.host, self.port) as server:
                if self.use_tls:
                    server.starttls()
                if self.username and self.password:
                    server.login(self.username, self.password)
                server.send_message(msg)

            return EmailSendResult(success=True, message_id=f"smtp-{self.host}")
        except smtplib.SMTPRecipientsRefused as e:
            return EmailSendResult(
                success=False,
                error=f"Recipient refused: {e}",
                is_permanent_failure=True,
            )
        except smtplib.SMTPServerDisconnected as e:
            return EmailSendResult(
                success=False,
                error=f"Server disconnected: {e}",
                is_permanent_failure=False,
            )
        except Exception as e:
            return EmailSendResult(
                success=False,
                error=str(e),
                is_permanent_failure=False,
            )


class ResendEmailProvider(EmailProvider):
    """Resend email provider (https://resend.com)."""

    def __init__(self, api_key: str, from_address: str):
        self.api_key = api_key
        self.from_address = from_address

    def send(self, message: SchemaEmailMessage) -> EmailSendResult:
        try:
            import requests

            response = requests.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": self.from_address,
                    "to": [message.to],
                    "subject": message.subject,
                    "html": message.html_body,
                    "text": message.text_body,
                },
                timeout=30,
            )
            response.raise_for_status()
            data = response.json()
            return EmailSendResult(success=True, message_id=data.get("id"))
        except Exception as e:
            # Check if it's a permanent failure (e.g., invalid email)
            error_str = str(e).lower()
            is_permanent = any(
                kw in error_str for kw in ["invalid", "bounce", "suppressed", "not found"]
            )
            return EmailSendResult(
                success=False,
                error=str(e),
                is_permanent_failure=is_permanent,
            )


class SendGridEmailProvider(EmailProvider):
    """SendGrid email provider."""

    def __init__(self, api_key: str, from_address: str):
        self.api_key = api_key
        self.from_address = from_address

    def send(self, message: SchemaEmailMessage) -> EmailSendResult:
        try:
            import requests

            response = requests.post(
                "https://api.sendgrid.com/v3/mail/send",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "personalizations": [
                        {
                            "to": [{"email": message.to}],
                            "subject": message.subject,
                        }
                    ],
                    "from": {"email": self.from_address},
                    "content": [
                        {"type": "text/html", "value": message.html_body},
                        {"type": "text/plain", "value": message.text_body or message.html_body},
                    ],
                },
                timeout=30,
            )
            response.raise_for_status()
            return EmailSendResult(success=True, message_id=response.headers.get("X-Message-Id"))
        except Exception as e:
            error_str = str(e).lower()
            is_permanent = any(
                kw in error_str for kw in ["invalid", "bounce", "blocked", "suppressed"]
            )
            return EmailSendResult(
                success=False,
                error=str(e),
                is_permanent_failure=is_permanent,
            )


def create_email_provider() -> EmailProvider:
    """Factory function to create the configured email provider."""
    settings = get_settings()

    # Create base provider based on configuration
    provider_type = settings.email_provider
    from_address = settings.email_from

    if provider_type == "console":
        base_provider: EmailProvider = ConsoleEmailProvider()
    elif provider_type == "smtp":
        if not settings.smtp_host or not settings.smtp_port:
            raise ValueError("SMTP host and port required for smtp provider")
        base_provider = SMTPEmailProvider(
            host=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username,
            password=settings.smtp_password.get_secret_value() if settings.smtp_password else None,
            use_tls=settings.smtp_use_tls,
            from_address=from_address,
        )
    elif provider_type == "resend":
        if not settings.resend_api_key:
            raise ValueError("Resend API key required for resend provider")
        base_provider = ResendEmailProvider(
            api_key=settings.resend_api_key.get_secret_value(),
            from_address=from_address,
        )
    elif provider_type == "sendgrid":
        if not settings.sendgrid_api_key:
            raise ValueError("SendGrid API key required for sendgrid provider")
        base_provider = SendGridEmailProvider(
            api_key=settings.sendgrid_api_key.get_secret_value(),
            from_address=from_address,
        )
    elif provider_type == "test":
        # Test mode uses console as underlying by default
        base_provider = ConsoleEmailProvider()
    else:
        raise ValueError(f"Unknown email provider: {provider_type}")

    # Wrap in test provider if test mode is enabled (provider == "test")
    if provider_type == "test":
        return TestEmailProvider(settings.test_email_recipient, base_provider)

    return base_provider


def send_email(
    to: str,
    subject: str,
    html_body: str,
    text_body: str | None = None,
) -> EmailSendResult:
    """Convenience function to send an email using the configured provider."""
    provider = create_email_provider()
    message = SchemaEmailMessage(to=to, subject=subject, html_body=html_body, text_body=text_body)
    return provider.send(message)