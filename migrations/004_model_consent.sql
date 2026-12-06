CREATE TABLE IF NOT EXISTS model_consents (
    uid BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('openai','anthropic'))
);
