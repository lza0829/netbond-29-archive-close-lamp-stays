"""夹具二：只归档臂 —— 关闸只归档会话、灯证不动，之后再轮换仍认原证。

只归档臂下：满步入网亮灯后关闸 → 灯仍亮、证仍有效（不得静默收证）、设备仍已入网；
随后轮换口开轮换须认原证（old_cred_id=原证），按旧证即废收旧发新。
本臂结论与夹具三（带动收口臂）相反可核。
"""
from __future__ import annotations

from harness import Server, check, finish, onboard_full, side_reads, snapshot


def main():
    print("== 夹具二：只归档臂 —— 关闸后再轮换仍认原证 ==")
    with Server("archive-only") as srv:
        st, rules = srv.post("/api/配网规", {"close_mode": "只归档"})
        check("配网规定调只归档", st == 200 and rules["close_mode"] == "只归档", str(rules))
        st, bad = srv.post("/api/配网规", {"close_mode": "又归档又收口"})
        check("关闸听法混用被拒(400)", st == 400, f"{st} {bad}")

        did, sid, cid = onboard_full(srv, "归档灯-E1", "NB-9201")
        w0 = snapshot(srv, did, sid)
        check("入网满步后灯亮证有效", w0["灯"] == "亮" and w0["有效证"] == [cid], str(w0))

        st, receipt = srv.post(f"/api/配网闸/{sid}/关闸")
        check("关闸成功(200)", st == 200, f"{st} {receipt}")
        check("回执写归档结果", receipt.get("archive_result") == "已入网归档·只归档", str(receipt))
        check("回执载关闸听法", receipt.get("关闸听法") == "只归档", str(receipt))
        check("回执灯对照亮→亮", receipt.get("灯对照") == {"前": "亮", "后": "亮"}, str(receipt))
        check("回执证对照原证不动", receipt.get("有效证对照") == {"前": [cid], "后": [cid]}, str(receipt))

        w1 = snapshot(srv, did, sid)
        check("关闸后立刻读：会话已关闸", w1["会话状态"] == "已关闸", str(w1))
        check("关闸后立刻读：灯仍亮", w1["灯"] == "亮", str(w1))
        check("只归档臂不得静默收证", w1["有效证"] == [cid], str(w1))
        check("关闸后立刻读：待入网册仍已入网", w1["入网态"] == "已入网", str(w1))
        check("摘要计数不动", w1["摘要"] == w0["摘要"], f"{w1['摘要']} vs {w0['摘要']}")

        rows = side_reads(srv, "只归档关闸后")
        line = [r for r in rows["关闸行"] if r["ref_id"] == sid]
        check("核读廊关闸行：只归档·灯证不动", any("只归档" in r["projection"] and "灯亮→亮" in r["projection"] and "有效证1→1" in r["projection"] for r in line), str(line))

        st, job = srv.post("/api/轮换口/开轮换", {"device_id": did})
        check("关闸后轮换口仍开轮换(200)", st == 200, f"{st} {job}")
        check("轮换口仍认原证", job.get("old_cred_id") == cid, str(job))
        _, creds = srv.get("/api/凭证匣")
        mine = {c["id"]: c for c in creds if c["device_id"] == did}
        check("原证按旧证即废收回", mine[cid]["status"] == "已收回" and mine[cid]["revoked_at"], str(mine[cid]))
        new_id = job["new_cred_id"]
        check("新证生效且版本递进", mine[new_id]["status"] == "有效" and mine[new_id]["token_ver"] == mine[cid]["token_ver"] + 1, str(mine[new_id]))
        rows = side_reads(srv, "只归档轮换后")
        check("轮换口旁读在册", any(j["id"] == job["id"] for j in rows["轮换口"]), str(rows["轮换口"]))

        print("  本臂结论：关闸后灯=亮、证=有效（与带动收口臂相反可核）")
    finish("夹具二·只归档后再轮换仍认原证")


if __name__ == "__main__":
    main()
