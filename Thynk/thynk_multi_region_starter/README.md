# Multi-region THYNK integration starter

Install: `pip install requests python-dotenv`

Copy `.env.example` to `.env`, fill credentials, and load the environment
(e.g. `from dotenv import load_dotenv; load_dotenv()`).

Usage:

```python
import json
from dotenv import load_dotenv
from app.integrations.thynk import ThynkClient

load_dotenv()

with open("uae_claim.json", encoding="utf-8") as f:
    uae_claim = json.load(f)

client = ThynkClient(timeout=30)
result = client.validate_claim(uae_claim, region="uae")
print(result["status"], result["rule_count"])
```

Use `region="ksa"` with the KSA-native payload. Do not send UAE JSON to KSA
or KSA JSON to UAE.

Known from the successful UAE Postman test:
- POST `/pubintegration/services/validate/claim`
- query: `type=DOH`, `validationType=Submission`, `name=...`, `handleType=API`
- bearer token
- body: `Header` + `Claim`

Known from previous KSA testing:
- gateway login `/auth-service/auth/login-by-key`
- validate `/integration-service/api/v1/services/validate`
- KSA payload uses lowercase `header` + `claims`
- KSA token lifetime was documented as seven days.

UAE token lifetime is not confirmed. The code prefers JWT `exp` or `expires_in`;
otherwise it uses a temporary 15-minute cache and logs a warning. Set
`THYNK_UAE_TOKEN_TTL_SECONDS` only after confirmation from THYNK.

The token cache is process-local. In multi-worker/container production,
replace it with Redis and a distributed lock. Do not log tokens or full
patient payloads. Keep raw response retention controlled because responses
may contain health information.

`code=-2002` is normalized as an authentication error. The client retries
once on HTTP 401, but does not automatically retry application-level `-2002`;
confirm THYNK's expected behavior before enabling that retry.
