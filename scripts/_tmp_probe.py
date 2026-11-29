import httpx

h = {
    "Origin": "http://localhost:3000",
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "content-type",
}
r = httpx.request(
    "OPTIONS",
    "http://localhost:8000/api/v1/auth/login",
    headers=h,
    trust_env=False,
    timeout=10,
)
print("preflight:", r.status_code, r.text)
print("headers:", {k: v for k, v in r.headers.items() if "access-control" in k.lower() or k.lower() == "vary"})

r2 = httpx.post(
    "http://localhost:8000/api/v1/auth/login",
    json={"username": "student01", "password": "Student@123456"},
    trust_env=False,
    timeout=30,
)
print("login:", r2.status_code, r2.text[:300])

r3 = httpx.get("http://localhost:8000/openapi.json", trust_env=False, timeout=30)
paths = sorted(r3.json().get("paths", {}).keys())
print("has /exam/exams:", "/api/v1/exam/exams" in paths)
