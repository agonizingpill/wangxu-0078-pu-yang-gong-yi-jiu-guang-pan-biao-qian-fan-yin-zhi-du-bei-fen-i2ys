"""独立复算两张清单指纹，验证 manifest_sha 可由清单证据原样重现。"""
import hashlib
import json
import urllib.request

BASE = "http://127.0.0.1:19657"


def post(path, body):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


token = post("/auth/login", {"username": "viewer", "password": "viewer-wangxu-demo"})["access_token"]
for code in ("MANIFEST-PSA-A", "MANIFEST-PSA-B"):
    req = urllib.request.Request(BASE + "/manifests/" + code)
    req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req) as resp:
        row = json.loads(resp.read())
    recomputed = hashlib.sha256(
        json.dumps(row["evidence"], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    print(code, "库内指纹=", row["manifest_sha"])
    print(code, "复算指纹=", recomputed, "=>", "一致" if recomputed == row["manifest_sha"] else "不符")

# 确认对外没有任何修改/删除接口（只有 POST 新增和 GET 查询）
req = urllib.request.Request(BASE + "/openapi.json")
with urllib.request.urlopen(req) as resp:
    spec = json.loads(resp.read())
mutating = sorted({m.upper() for p in spec["paths"].values() for m in p} - {"GET", "POST"})
print("非 GET/POST 的 HTTP 方法（应为空）:", mutating)
