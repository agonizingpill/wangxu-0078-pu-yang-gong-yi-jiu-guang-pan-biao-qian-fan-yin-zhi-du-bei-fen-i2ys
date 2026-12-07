"""合作馆公益片交接场景：四份同内容实物盘，两份可交、一份回读失败、一份备盘晚到。

只用标准库，python -I 运行；每一步都留下 HTTP 状态、请求号和响应体作为可回查凭据。
"""
import hashlib
import json
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:19657"
CONTENT_SHA = hashlib.sha256(b"public-welfare-film:gongyi-2026-pm").hexdigest()
WRONG_SHA = hashlib.sha256(b"tampered-readback-PSA-C").hexdigest()

evidence = []


def call(method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            status, text, rid = resp.status, resp.read().decode(), resp.headers.get("X-Request-Id")
    except urllib.error.HTTPError as exc:
        status, text, rid = exc.code, exc.read().decode(), exc.headers.get("X-Request-Id")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = text
    record = {"method": method, "path": path, "status": status, "request_id": rid, "response": payload}
    evidence.append(record)
    print(f"{method} {path} -> {status} (rid={rid})")
    return status, payload, rid


def login(username, password):
    status, payload, _ = call("POST", "/auth/login", body={"username": username, "password": password})
    assert status == 200, payload
    return payload["access_token"]


def expect(status, wanted, note):
    assert status == wanted, f"{note}: 期望 {wanted} 实得 {status}"
    print(f"  ✓ {note}")


# 四张同内容公益片实物盘（第三张下午回读失败，第四张是库房备盘）
discs = [
    ("PSA-A", "RING-PSA-A", "0101010101010101", [0.10, 0.20, 0.30, 0.40, 0.50, 0.60]),
    ("PSA-B", "RING-PSA-B", "0202020202020202", [0.60, 0.50, 0.40, 0.30, 0.20, 0.10]),
    ("PSA-C", "RING-PSA-C", "0404040404040404", [0.15, 0.45, 0.75, 0.85, 0.55, 0.25]),
    ("PSA-D", "RING-PSA-D", "0808080808080808", [0.90, 0.80, 0.70, 0.60, 0.50, 0.40]),
]

admin = login("admin", "admin-wangxu-demo")
operator = login("operator", "operator-wangxu-demo")
viewer = login("viewer", "viewer-wangxu-demo")

# 1. 主管登记四张实物盘，同一声明摘要、可归档授权
for code, ring, proto, marks in discs:
    status, payload, _ = call("POST", "/accessions", admin, {
        "code": code, "title": "潮桥公益片下午交接批次", "physical_ring": ring,
        "license": "authorised", "declared_digest": CONTENT_SHA,
        "prototype_hex": proto, "radial_landmarks": marks,
    })
    expect(status, 201, f"登记实物盘 {code}（盘环 {ring}）")

# 2. 志愿者录四张盘自己的光学标签
for code, _ring, proto, marks in discs:
    insp = "INSP-" + code
    status, _, _ = call("POST", f"/accessions/{code}/labels", operator, {
        "code": insp, "label_hex": proto, "radii": marks, "optical_ref": "OPT-" + code,
    })
    expect(status, 201, f"{code} 自己的标签证据 {insp}")

# 3. 入队并等待每张盘自己的标签近邻校勘结论
for code, *_ in discs:
    insp = "INSP-" + code
    status, job, _ = call("POST", f"/labels/{insp}/predict", operator)
    expect(status, 202, f"{code} 标签校勘入队")
    job_id = job["job"]["id"]
    for _ in range(40):
        status, detail, _ = call("GET", f"/jobs/{job_id}", operator)
        if detail["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.25)
    expect(detail["status"], "succeeded", f"{code} 校勘完成")
    pred = detail["result"]
    assert pred["nearest_accession"] == code and pred["score"] <= 0.20 and pred["margin"] >= 0.055
    print(f"  ✓ {code} 最近邻={pred['nearest_accession']} 距离={pred['score']:.4f} 间距={pred['margin']:.4f}")

# 4. 志愿者逐张核验盘面背面盘环
for code, ring, *_ in discs:
    status, _, _ = call("POST", f"/labels/INSP-{code}/reverse-proof", operator, {
        "physical_ring": ring, "photo_ref": "PHOTO-" + code, "reverse_checked": True,
    })
    expect(status, 201, f"{code} 背面盘环 {ring} 见证")

# 5. 前两张：只读回读，摘要精确匹配
for code in ("PSA-A", "PSA-B"):
    status, payload, _ = call("POST", f"/labels/INSP-{code}/readbacks", operator, {
        "code": "RB-" + code, "observed_sha": CONTENT_SHA,
        "device_receipt": "RECEIPT-" + code, "write_blocked": True,
    })
    expect(status, 201, f"{code} 只读回读通过，回读号 RB-{code}")
    assert payload["observed_sha"] == CONTENT_SHA

# 6. 第三张：回读摘要对不上（写保护开着，但摘要错）——必须拒绝且不留回读记录
status, fail1, rid_c1 = call("POST", "/labels/INSP-PSA-C/readbacks", operator, {
    "code": "RB-PSA-C", "observed_sha": WRONG_SHA,
    "device_receipt": "RECEIPT-PSA-C-FAIL", "write_blocked": True,
})
expect(status, 409, "PSA-C 摘要不匹配被拒绝")
# 再演示一次未开写保护也被拒绝，原盘失败过程全部留痕
status, fail2, rid_c2 = call("POST", "/labels/INSP-PSA-C/readbacks", operator, {
    "code": "RB-PSA-C", "observed_sha": CONTENT_SHA,
    "device_receipt": "RECEIPT-PSA-C-FAIL2", "write_blocked": False,
})
expect(status, 409, "PSA-C 未写保护被拒绝")

status, payload, _ = call("GET", "/readbacks/RB-PSA-C", viewer)
expect(status, 404, "PSA-C 没有任何不可变回读记录入库（失败不占份数）")

# 7. 独立主管按盘逐张签发清单：只认本盘自己的标签/盘环/回读
signed = {}
for code in ("PSA-A", "PSA-B"):
    status, manifest, _ = call("POST", f"/accessions/{code}/manifests", admin, {
        "code": "MANIFEST-" + code, "readback_code": "RB-" + code,
    })
    expect(status, 201, f"主管签发 {code} 的交接清单 MANIFEST-{code}")
    signed[code] = manifest

# 8. 失败盘不能占份数：PSA-C 无回读，签单必然失败
status, payload, rid_c_manifest = call("POST", "/accessions/PSA-C/manifests", admin, {
    "code": "MANIFEST-PSA-C", "readback_code": "RB-PSA-C",
})
expect(status, 404, "PSA-C 无回读证据，无法签发清单")

# 9. 每份只认自己盘的回读：拿 B 的回读去签 A 必须冲突
status, payload, _ = call("POST", "/accessions/PSA-A/manifests", admin, {
    "code": "MANIFEST-PSA-A-AGAIN", "readback_code": "RB-PSA-B",
})
expect(status, 409, "B 盘回读不能绑到 A 盘（实物与回读必须同盘）")

# 10. 清单一次性、不可覆盖：A 盘重复签发被唯一约束拒绝
status, payload, rid_dup = call("POST", "/accessions/PSA-A/manifests", admin, {
    "code": "MANIFEST-PSA-A-DUP", "readback_code": "RB-PSA-A",
})
expect(status, 409, "A 盘清单已存在，重复签发被拒绝")

# 11. 独立性：志愿者不能自己签单
status, payload, rid_forbid = call("POST", "/accessions/PSA-B/manifests", operator, {
    "code": "MANIFEST-PSA-B-OP", "readback_code": "RB-PSA-B",
})
expect(status, 403, "志愿者无权签发（主管须独立于实物证据）")

# 12. 观察员复核两张已交清单的指纹
before = {}
for code in ("PSA-A", "PSA-B"):
    status, manifest, _ = call("GET", f"/manifests/MANIFEST-{code}", viewer)
    expect(status, 200, f"观察员复核 MANIFEST-{code}")
    before[code] = {"manifest_sha": manifest["manifest_sha"], "released_at": manifest["released_at"],
                    "evidence": manifest["evidence"]}

# 13. 库房备盘 D 的回读晚到（交接时点之后才完成）
time.sleep(1.05)
status, late, _ = call("POST", "/labels/INSP-PSA-D/readbacks", operator, {
    "code": "RB-PSA-D", "observed_sha": CONTENT_SHA,
    "device_receipt": "RECEIPT-PSA-D-LATE", "write_blocked": True,
})
expect(status, 201, "备盘 PSA-D 晚到回读入库（独立追加，不动旧记录）")
assert late["recorded_by"] == "operator"

# 14. 晚到记录不能覆盖：已交清单指纹、时间、证据原样可回查
for code in ("PSA-A", "PSA-B"):
    status, manifest, _ = call("GET", f"/manifests/MANIFEST-{code}", viewer)
    expect(status, 200, f"晚到回读后 MANIFEST-{code} 仍可查")
    assert manifest["manifest_sha"] == before[code]["manifest_sha"], "清单指纹被改变"
    assert manifest["released_at"] == before[code]["released_at"], "签发时间被改变"
    assert manifest["evidence"] == before[code]["evidence"], "清单证据被改变"
    print(f"  ✓ MANIFEST-{code} 指纹/时间/证据与晚到前完全一致")

# D 的回读不能冒充 A 的回读重新签 A
status, payload, _ = call("POST", "/accessions/PSA-A/manifests", admin, {
    "code": "MANIFEST-PSA-A-SWAP", "readback_code": "RB-PSA-D",
})
expect(status, 409, "D 盘晚到回读不能替换 A 盘已绑定的回读")

# 15. 审计轨迹：失败与拒绝事件都带请求号留痕
status, audit, _ = call("GET", "/audit?limit=100", admin)
expect(status, 200, "拉取审计事件")
audit_ids = {row["request_id"]: row for row in audit}
for rid, note in ((rid_c1, "PSA-C 摘要失败"), (rid_c2, "PSA-C 写保护失败"),
                  (rid_dup, "重复签发拒绝"), (rid_forbid, "越权签发拒绝")):
    row = audit_ids.get(rid)
    assert row and row["status"] in (409, 403), f"{note} 审计缺失: {rid}"
    print(f"  ✓ 审计留痕 {note}: {row['method']} {row['path']} {row['status']} at {row['happened_at']}")

with open("/tmp/demo_run/evidence.json", "w", encoding="utf-8") as fh:
    json.dump({"content_sha": CONTENT_SHA, "wrong_sha": WRONG_SHA,
               "signed": signed, "late_readback": late,
               "failures": {"digest_mismatch": fail1, "not_write_blocked": fail2},
               "requests": evidence, "audit": audit}, fh, ensure_ascii=False, indent=2, default=str)
print("\n证据已写入 /tmp/demo_run/evidence.json")
print("可交份数: 2 -> MANIFEST-PSA-A(PSA-A/RING-PSA-A/RB-PSA-A), MANIFEST-PSA-B(PSA-B/RING-PSA-B/RB-PSA-B)")
