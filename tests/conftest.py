import os
# The suite drives the API from a single client address far faster than a human; the dedicated rate-limit tests lower these explicitly.
os.environ.setdefault("NEXORA_RATE_LIMIT", "1000000"); os.environ.setdefault("NEXORA_HEAVY_RATE_LIMIT", "1000000"); os.environ.setdefault("NEXORA_AUTH_RATE_LIMIT", "1000000")
