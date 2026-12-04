"""
Configuration settings for KRAFZEN AI backend
"""



from typing import Optional

from dotenv import load_dotenv
from pydantic_settings import BaseSettings

load_dotenv()

class Settings(BaseSettings):
    """Application settings"""
    
    # App Info
    APP_NAME: str = "KRAFZEN AI"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = False
    ENVIRONMENT: str = "development"
    
    # CORS - Store as string to avoid JSON parsing issues with List[str]
    # Access via ALLOWED_ORIGINS_LIST property which converts to list
    # Includes wildcard for Vercel preview deployments (e.g., krafzen-ai-staging-*.vercel.app)
    ALLOWED_ORIGINS: str = (
        "http://localhost:3000,"
        "http://localhost:3001,"
        "http://localhost:5173,"
        "http://127.0.0.1:5500,"
        "http://localhost:5500,"
        "http://127.0.0.1:8080,"
        "http://localhost:8080,"
        "https://project-7ifnz.vercel.app,"
        "https://krafzen-ai-staging.vercel.app,"
        "https://staging.krafzen.com,"
        "https://www.staging.krafzen.com,"
        "https://krafzen.com,"
        "https://www.krafzen.com,"
        "https://app.krafzen.com,"
        "https://enterprise-white-label.vercel.app"
    )

    @property
    def ALLOWED_ORIGINS_LIST(self) -> list[str]:
        """Get ALLOWED_ORIGINS as a list"""
        if not self.ALLOWED_ORIGINS:
            return ["http://localhost:3000", "http://127.0.0.1:5500"]
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(',') if origin.strip()]
    
    # Supabase
    SUPABASE_URL: str = ""
    SUPABASE_PROJECT_ID: str = ""
    SUPABASE_KEY: str = ""  
    SUPABASE_ANON_KEY: str = ""  
    SUPABASE_SERVICE_ROLE_KEY: str = ""  
    SUPABASE_JWT_SECRET: str = ""
    DEFAULT_STORAGE_REGION: str = "us-east-1"
    DEFAULT_STORAGE_BUCKET: str = "dxf-files"

    # OpenAI API
    OPENAI_API_KEY: str = ""
    
    # GPT-4 Parser Configuration
    GPT_MODEL: str = "gpt-4-turbo-preview"
    GPT_MAX_TOKENS: int = 2000
    GPT_TEMPERATURE: float = 0.3
    
    # Hugging Face Configuration (for CADLLM model)
    HF_TOKEN: str | None = None
    HF_MODEL_NAME: str | None = None  # e.g., "username/cad-llm-krafzen"
    HF_ENDPOINT_URL: str | None = None  # Optional: custom endpoint URL (e.g., Hugging Face Space)
    HF_TIMEOUT: int = 180  # Timeout in seconds for API calls
    
    # File Upload Configuration
    MAX_FILE_SIZE_MB: float = 25.0
    ALLOWED_AUDIO_FORMATS: str = "mp3,wav,m4a,ogg,flac,webm"

    # Ollama Configuration
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL_NAME: str = "fine-tuned-model"

    # Gemini Configuration
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    GEMINI_IMAGE_MODEL: str = "gemini-3.1-flash-lite-image"
    GEMINI_ALLOW_PAID_IMAGE_GENERATION: bool = False
    GEMINI_ALLOW_PAID_ROOM_INTERPRETATION: bool = False
    GEMINI_ALLOW_PAID_VOICE_TRANSCRIPTION: bool = False
    GEMINI_ALLOW_PAID_FIELD_INTERPRETATION: bool = False
    # Explicitly enabled only on the dedicated QA database or disposable CI.
    QA_SYNTHETIC_GENERATION: bool = False

    # A six-threshold IRC-style prototype is NOT adopted jurisdictional code
    # compliance and currently lacks verified code-edition/section provenance.
    # Keep disabled for customer chat by default. The prototype may be
    # explicitly enabled only in isolated evaluation environments until a
    # licensed, jurisdiction-aware rule engine has qualified evidence.
    COMPLIANCE_US_IRC_ENABLED: bool = False
    
    # Stable Diffusion / Image Config
    USE_GEMINI_FOR_IMAGE: bool = True

    # DWG export (DXF → DWG conversion)
    # Recommended local converter: ODA File Converter (command often: ODAFileConverter)
    DWG_CONVERTER_TYPE: str = "LIBREDWG"
    DWG_ODA_USE_AUTHORIZED: bool = False  # operator confirms appropriate usage rights
    DWG_LIBREDWG_DWG2DXF: str = "dwg2dxf"
    DWG_LIBREDWG_DXF2DWG: str = "dxf2dwg"
    DWG_CONVERTER_CMD: str = ""  # e.g. "ODAFileConverter"
    DWG_ODA_DEB_URL: str | None = None  # HTTPS presigned URL to Linux x64 .deb (fallback)
    # Preferred on Render: direct R2 API download (avoids presign 400 issues)
    R2_ACCESS_KEY_ID: str | None = None
    R2_SECRET_ACCESS_KEY: str | None = None
    R2_ENDPOINT_URL: str | None = None  # e.g. https://<account>.r2.cloudflarestorage.com
    R2_ODA_BUCKET: str | None = None  # e.g. krafzen-build-private
    R2_ODA_OBJECT_KEY: str | None = None  # e.g. ODAFileConverter_QT6_lnxX64_8.3dll_27.1.deb

    # External DXF Service (Removed in favor of local Potrace)
    # API_2_CONVERT_KEY / URL removed.
    
    # Simple Local DXF Generation is now default and only option.
    DXF_GENERATION_METHOD: str = "LOCAL"  # LOCAL only; retired API modes fail closed

    # Stripe
    STRIPE_SECRET_KEY: str | None = None
    STRIPE_WEBHOOK_SECRET: str | None = None
    STRIPE_PRICE_ID_100_MINS: str | None = None  # Price ID for purchasing minutes
    STRIPE_LIVE_MODE: bool = False  # True only in Vercel Production; disables mock payments

    # Subscription Price IDs
    STRIPE_PRICE_ID_STARTER_MONTHLY: str | None = None
    STRIPE_PRICE_ID_STARTER_ANNUAL: str | None = None
    STRIPE_PRICE_ID_PROFESSIONAL_MONTHLY: str | None = None
    STRIPE_PRICE_ID_PROFESSIONAL_ANNUAL: str | None = None
    STRIPE_PRICE_ID_ENTERPRISE_MONTHLY: str | None = None
    STRIPE_PRICE_ID_ENTERPRISE_ANNUAL: str | None = None

    # Dodo Payments
    DODO_PAYMENTS_API_KEY: str | None = None
    DODO_PAYMENTS_TEST_API_KEY: str | None = None
    DODO_PAYMENTS_WEBHOOK_SECRET: str | None = None
    DODO_PAYMENTS_WEBHOOK_ENDPOINT_ID: str | None = None
    DODO_PAYMENTS_ENVIRONMENT: str = "live_mode"  # test_mode | live_mode

    # Dodo Product IDs
    DODO_PRODUCT_ID_STARTER_MONTHLY: str | None = "pdt_0NptIUxBB6ax8M2pe8Jc2"
    DODO_PRODUCT_ID_STARTER_ANNUAL: str | None = "pdt_0NptIUnfunV7bYoJ9dtUE"
    DODO_PRODUCT_ID_PROFESSIONAL_MONTHLY: str | None = "pdt_0NptIUuKMySW5tuz5FgRk"
    DODO_PRODUCT_ID_PROFESSIONAL_ANNUAL: str | None = "pdt_0NptIUjvCnzjEpS7tZdLo"
    DODO_PRODUCT_ID_ENTERPRISE_MONTHLY: str | None = "pdt_0NptIUsLytgIvdbPve7kh"
    DODO_PRODUCT_ID_ENTERPRISE_ANNUAL: str | None = "pdt_0NptIUqA05KZHkdnENr3r"

    # External Links
    CALENDLY_URL: str = "https://calendly.com/" # Default or empty


    
    @property
    def ALLOWED_AUDIO_FORMATS_LIST(self) -> list[str]:
        """Get ALLOWED_AUDIO_FORMATS as a list"""
        if not self.ALLOWED_AUDIO_FORMATS:
            return ["mp3", "wav", "m4a", "ogg", "flac", "webm"]
        return [fmt.strip().lower() for fmt in self.ALLOWED_AUDIO_FORMATS.split(',') if fmt.strip()]
    
    # App/Security
    SECRET_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    FRONTEND_URL: str = "http://localhost:3000"
    # Optional HTTPS transactional email; never put sending credentials in frontend.
    NOTIFICATION_EMAIL_ENABLED: bool = False
    NOTIFICATION_EMAIL_FROM: str = ""
    INVITE_EMAIL_ENABLED: bool = False
    RESEND_API_KEY: str = ""
    INVITE_EMAIL_FROM: str = ""
    
    # Render
    PORT: int = 8000
    
    # Monitoring
    SENTRY_DSN: str | None = None
    LOG_LEVEL: str = "INFO"
    
    # Render Configuration (optional)
    RENDER_SERVICE_ID_PRODUCTION: str = ""
    RENDER_SERVICE_ID_STAGING: str = ""

    # Non-secret, operator-recorded provider metadata (never a guarantee).
    RESIDENCY_EVIDENCE_PROJECT_ID: str = ""
    RESIDENCY_EVIDENCE_DATABASE_REGION: str = ""
    RESIDENCY_EVIDENCE_RENDER_REGION: str = ""
    RESIDENCY_EVIDENCE_RECORDED_AT: str = ""

    # Enterprise: US Sovereign Region Secret References
    # Supabase REST API client uses the HTTPS URL and service role key.
    SUPABASE_URL_US: Optional[str] = None
    SUPABASE_SERVICE_ROLE_KEY_US: Optional[str] = None
    SUPABASE_DATABASE_URL_US: Optional[str] = None
    SUPABASE_STORAGE_URL_US: Optional[str] = None
    SUPABASE_STORAGE_KEY_US: Optional[str] = None
    SUPABASE_STORAGE_BUCKET_US: str = "krafzen-us-files"
    SUPABASE_STORAGE_REGION_US: str = "us-east-1"

    # US Regional Background Queue & Processing
    US_QUEUE_NAME: str = "krafzen-us-export-jobs"
    US_WORKER_POOL: str = "render-us-nodes"
    
    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  

settings = Settings()
