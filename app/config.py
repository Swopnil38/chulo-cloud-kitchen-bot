"""Application settings loaded from environment variables and `.env`."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.contracts import Channel, OrderStatus, PaymentMethod

ESEWA_TEST_SECRET = "8gBm/:&EnhH.1/q("

_ESEWA_FORM = {
    "test": "https://rc-epay.esewa.com.np/api/epay/main/v2/form",
    "live": "https://epay.esewa.com.np/api/epay/main/v2/form",
}
_ESEWA_STATUS = {
    "test": "https://uat.esewa.com.np/api/epay/transaction/status/",
    "live": "https://epay.esewa.com.np/api/epay/transaction/status/",
}
_KHALTI_BASE = {
    "test": "https://dev.khalti.com/api/v2/",
    "live": "https://khalti.com/api/v2/",
}


def _csv(value: str) -> list[str]:
    return [part.strip().lower() for part in value.split(",") if part.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ---- app ----
    app_env: Literal["dev", "prod"] = "dev"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    app_secret_key: str = ""
    public_base_url: str = "http://localhost:8000"
    database_url: str = "sqlite:///data/kitchen.db"
    log_level: str = "INFO"
    log_dir: str = "data/logs"
    tickets_dir: str = "data/tickets"

    # ---- kitchen / business ----
    kitchen_name: str = "Himalayan Cloud Kitchen"
    kitchen_phone: str = ""
    # one line under the kitchen name on the public home page ("/")
    kitchen_tagline: str = "Momo, thakali and sekuwa, cooked fresh and delivered hot."
    # WhatsApp number customers chat with, in international form (9779812345678): the payment
    # pages show a "Return to WhatsApp" button (wa.me link) when it is set
    whatsapp_chat_number: str = ""
    timezone: str = "Asia/Kathmandu"
    open_hours: str = "10:00-21:30"
    order_prefix: str = "CK"
    min_order_npr: int = 300
    delivery_fee_npr: int = 100
    free_delivery_above_npr: int = 2000
    session_timeout_minutes: int = 60
    order_payment_timeout_minutes: int = 60
    handoff_minutes: int = 30
    menu_file: str = "data/menu.yaml"
    # web store offers (percent off a category, buy X get Y, free delivery over); "" = none
    offers_file: str = "data/offers.yaml"
    faq_file: str = "data/faq.md"
    messages_file: str = "data/messages.yaml"

    # ---- Meta ----
    meta_graph_version: str = "v26.0"
    meta_verify_token: str = ""
    meta_app_secret: str = ""

    messenger_enabled: bool = False
    messenger_page_access_token: str = ""

    instagram_enabled: bool = False
    instagram_api_mode: Literal["instagram_login", "facebook_login"] = "instagram_login"
    instagram_access_token: str = ""
    instagram_app_secret: str = ""

    whatsapp_enabled: bool = False
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_mark_read: bool = True
    whatsapp_monthly_free: int = 1000
    whatsapp_budget_warn_at: int = 800
    whatsapp_hard_stop: bool = False
    # cloud_api = official WhatsApp Cloud API (default); web_bridge = unofficial linked-device
    # bridge (bridge/whatsapp-web), see docs/WHATSAPP_WEB_BRIDGE.md
    whatsapp_provider: Literal["cloud_api", "web_bridge"] = "cloud_api"
    bridge_url: str = "http://127.0.0.1:3001"
    bridge_token: str = ""
    bridge_port: int = 3001
    bridge_max_inbound_per_minute: int = 12
    # web bridge: send a choice of 2-12 options as a WhatsApp poll the customer taps (typed
    # numbers keep working); false = numbered text menus only
    whatsapp_web_polls: bool = True

    notify_statuses_messenger: str = "confirmed,ready,out_for_delivery"
    notify_statuses_instagram: str = "confirmed,ready,out_for_delivery"
    notify_statuses_whatsapp: str = "out_for_delivery"

    # ---- AI ----
    llm_provider: Literal["ollama", "openai_compat", "none"] = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:1.5b"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: float = 8

    # ---- payments ----
    payment_methods: str = "cod,esewa,khalti,fonepay"
    esewa_env: Literal["test", "live"] = "test"
    esewa_product_code: str = "EPAYTEST"
    esewa_secret_key: str = ESEWA_TEST_SECRET
    esewa_form_url: str = ""
    esewa_status_url: str = ""
    khalti_env: Literal["test", "live"] = "test"
    khalti_secret_key: str = ""
    khalti_base_url: str = ""
    fonepay_qr_image: str = "data/fonepay_qr.png"

    # ---- kitchen output ----
    excel_dir: str = "data/orders"
    printer_backend: Literal["escpos_network", "escpos_usb", "system", "file", "none"] = "file"
    printer_host: str = ""
    printer_port: int = 9100
    printer_usb_vendor_id: str = ""
    printer_usb_product_id: str = ""
    printer_name: str = ""
    printer_columns: int = 48
    print_copies: int = 1

    # ---- tap-to-order web page (/o/<token>) ----
    # the bot sends WhatsApp customers a personal link to a menu page with + / - buttons
    web_order_enabled: bool = False
    web_order_channels: str = "whatsapp"
    # HMAC key for the links; empty = derived from APP_SECRET_KEY (setup scripts fill it in)
    web_order_secret: str = ""
    web_order_link_minutes: int = 120

    # ---- web store ("/": search, cart, checkout, order tracking) ----
    web_store_enabled: bool = True
    # status changes a web customer hears about on WhatsApp (needs WhatsApp linked)
    notify_statuses_web: str = "preparing,out_for_delivery"
    whatsapp_notify_web_orders: bool = True
    store_max_orders_per_phone_hour: int = 5
    # "schedule for later today" at checkout: slot length and the earliest slot from now
    # (DELIVERY_SLOT_MINUTES=0 offers "as soon as possible" only)
    delivery_slot_minutes: int = 30
    delivery_lead_minutes: int = 45

    # ---- web store login (phone number + one-time code) ----
    # test: no SMS is sent and the code is always TEST_OTP_CODE (shown on the login page);
    # sms: a real SMS provider sends a random code (see docs/WEB_STORE.md, not built in yet)
    otp_mode: Literal["test", "sms"] = "test"
    test_otp_code: str = "123456"
    # in test mode only these numbers (comma separated) may log in; empty = login is off.
    # Keeps the fixed test code from opening other customers' orders on the live site.
    test_login_phones: str = ""
    otp_minutes: int = 10                       # a code is valid this long
    otp_max_attempts: int = 5                   # wrong codes before the number is locked
    otp_lockout_minutes: int = 30
    otp_codes_per_phone_hour: int = 5           # codes one number may request per hour
    customer_session_days: int = 30
    sms_provider: str = ""                      # e.g. sparrow, aakash (for OTP_MODE=sms)
    sms_api_token: str = ""
    sms_sender_id: str = ""

    # ---- liquor (menu categories with section: liquor) ----
    liquor_enabled: bool = True
    liquor_hours: str = "11:00-22:00"           # Kathmandu time; equal times = all day
    liquor_min_age: int = 18
    liquor_dry_days: str = ""                   # YYYY-MM-DD,YYYY-MM-DD: no liquor sales

    # ---- kitchen screen ----
    kitchen_username: str = "kitchen"
    kitchen_password: str = ""
    # let the kitchen board (/kitchen) through the Cloudflare tunnel. Only requests that passed
    # Cloudflare Access (they carry its Cf-Access-Jwt-Assertion header) get in, and the kitchen
    # password is still asked. Set up Access first: docs/DEPLOYMENT.md, "Kitchen board online".
    kitchen_public: bool = False
    # with KITCHEN_PUBLIC: also demand Cloudflare Access in front (recommended). false = the
    # kitchen password alone guards the board on the internet
    kitchen_public_require_access: bool = True
    kitchen_refresh_seconds: int = 10

    @field_validator("test_otp_code")
    @classmethod
    def _otp_code(cls, value: str) -> str:
        if not (value.isdigit() and 4 <= len(value) <= 8):
            raise ValueError("TEST_OTP_CODE must be 4 to 8 digits")
        return value

    @field_validator("liquor_hours")
    @classmethod
    def _hours_spec(cls, value: str) -> str:
        from app.core.clock import parse_open_hours

        parse_open_hours(value)   # ValueError -> a clear settings error at startup
        return value

    # ------------------------------------------------------------------ helpers

    @property
    def test_login_phone_set(self) -> frozenset[str]:
        """TEST_LOGIN_PHONES as normalised 98XXXXXXXX numbers (bad entries are dropped)."""
        from app.core.validators import normalize_np_phone

        return frozenset(p for p in (normalize_np_phone(part.strip())
                                     for part in self.test_login_phones.split(","))
                         if p)

    @property
    def data_dir(self) -> Path:
        return Path("data")

    def enabled_payment_methods(self) -> list[PaymentMethod]:
        out: list[PaymentMethod] = []
        for name in _csv(self.payment_methods):
            try:
                method = PaymentMethod(name)
            except ValueError:
                continue
            if method not in out:
                out.append(method)
        return out

    def notify_statuses(self, channel: Channel) -> set[OrderStatus]:
        raw = {
            Channel.MESSENGER: self.notify_statuses_messenger,
            Channel.INSTAGRAM: self.notify_statuses_instagram,
            Channel.WHATSAPP: self.notify_statuses_whatsapp,
            Channel.WEB: self.notify_statuses_web,
        }.get(channel, self.notify_statuses_messenger)
        out: set[OrderStatus] = set()
        for name in _csv(raw):
            try:
                out.add(OrderStatus(name))
            except ValueError:
                continue
        return out

    def web_order_for(self, channel: Channel) -> bool:
        """True when customers on `channel` get tap-to-order links (prod: https links only)."""
        return (self.web_order_enabled and channel.value in _csv(self.web_order_channels)
                and (self.app_env == "dev" or self.public_base_url.startswith("https://")))

    @property
    def whatsapp_web_bridge(self) -> bool:
        """True when WhatsApp runs through the unofficial linked-device bridge."""
        return self.whatsapp_provider == "web_bridge"

    @property
    def whatsapp_metered(self) -> bool:
        """Cloud API messages count against Meta's quota and 24 h window; the bridge's do not."""
        return not self.whatsapp_web_bridge

    def esewa_form_url_resolved(self) -> str:
        return self.esewa_form_url or _ESEWA_FORM[self.esewa_env]

    def esewa_status_url_resolved(self) -> str:
        return self.esewa_status_url or _ESEWA_STATUS[self.esewa_env]

    def khalti_base_url_resolved(self) -> str:
        url = self.khalti_base_url or _KHALTI_BASE[self.khalti_env]
        return url if url.endswith("/") else url + "/"

    def instagram_app_secret_resolved(self) -> str:
        return self.instagram_app_secret or self.meta_app_secret

    def validate_for_prod(self) -> list[str]:
        problems: list[str] = []
        if not self.app_secret_key:
            problems.append("APP_SECRET_KEY is required")
        if not self.meta_verify_token:
            problems.append("META_VERIFY_TOKEN is required")
        if not self.kitchen_password:
            problems.append("KITCHEN_PASSWORD is required")
        if self.messenger_enabled:
            if not self.messenger_page_access_token:
                problems.append("MESSENGER_PAGE_ACCESS_TOKEN is required (Messenger enabled)")
            if not self.meta_app_secret:
                problems.append("META_APP_SECRET is required (Messenger enabled)")
        if self.instagram_enabled:
            if not self.instagram_access_token:
                problems.append("INSTAGRAM_ACCESS_TOKEN is required (Instagram enabled)")
            if not self.instagram_app_secret_resolved():
                problems.append("INSTAGRAM_APP_SECRET or META_APP_SECRET is required")
        if self.whatsapp_enabled and self.whatsapp_web_bridge:
            if not self.bridge_token:
                problems.append("BRIDGE_TOKEN is required (WHATSAPP_PROVIDER=web_bridge)")
        elif self.whatsapp_enabled:
            if not self.whatsapp_access_token:
                problems.append("WHATSAPP_ACCESS_TOKEN is required (WhatsApp enabled)")
            if not self.whatsapp_phone_number_id:
                problems.append("WHATSAPP_PHONE_NUMBER_ID is required (WhatsApp enabled)")
            if not self.meta_app_secret:
                problems.append("META_APP_SECRET is required (WhatsApp enabled)")
        if self.esewa_env == "live" and self.esewa_secret_key == ESEWA_TEST_SECRET:
            problems.append("ESEWA_SECRET_KEY is still the public test key while ESEWA_ENV=live")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()
