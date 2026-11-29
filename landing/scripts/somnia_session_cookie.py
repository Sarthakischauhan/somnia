"""Build the Supabase SSR auth cookie for the local stub user (screenshot setup only)."""
import base64, json, time
def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
exp = int(time.time()) + 30 * 86400
uid = "00000000-0000-0000-0000-00000000d0e5"
jwt = ".".join([b64u(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()),
                b64u(json.dumps({"sub": uid, "role": "authenticated", "aud": "authenticated", "exp": exp, "email": "maya@acme.dev"}).encode()),
                b64u(b"local-stub-signature")])
session = {"access_token": jwt, "token_type": "bearer", "expires_in": 30 * 86400, "expires_at": exp,
           "refresh_token": "local-stub-refresh",
           "user": {"id": uid, "aud": "authenticated", "role": "authenticated", "email": "maya@acme.dev",
                    "user_metadata": {"user_name": "maya-acme", "full_name": "Maya Rao"}, "app_metadata": {"provider": "github"}}}
print("sb-127-auth-token=base64-" + b64u(json.dumps(session).encode()))
