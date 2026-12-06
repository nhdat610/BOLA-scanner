import re

# Keys whose values are credentials or personal data. Matching is by whole
# word (not substring) so that identifier fields such as "orderNumber" or
# "sessionCount" are NOT hidden from the analyzer.
_EXACT = {
    "authorization", "cookie", "setcookie", "token", "password", "passwd",
    "secret", "apikey", "session", "sessionid", "email", "phone",
    "phonenumber", "fullname", "firstname", "lastname", "accesstoken",
    "refreshtoken", "idtoken", "jwt", "csrf", "xsrf", "xapikey",
}
_WORDS = {"password", "passwd", "secret", "token", "email", "phone", "jwt"}


def is_sensitive_key(key):
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key)).lower()
    text = text.replace("-", "_")
    if text.replace("_", "") in _EXACT:
        return True
    parts = [part for part in text.split("_") if part]
    return bool(parts) and (parts[0] in _WORDS or parts[-1] in _WORDS)
