"""夹具三：带动收口臂 —— 关闸带动熄灯收证，有效计数与灯同跳，同屏可核。

带动收口臂下：满步入网亮灯后关闸 → 同一笔事务内灯熄、证收回、设备退待入网；
核读廊摘要的有效凭证数与亮灯数同跳（同屏可核）；不得留下亮灯+有效证双花；
轮换口不再认原证（未入网拒轮换）；非已入网会话关闸走旧路归档，不与本叉混账。
本臂结论与夹具二（只归档臂）相反可核。
"""
from __future__ import annotations

from harness import Server, check, finish, onboard_full, side_reads, snapshot


def main():
    print("== 夹具三：带动收口臂 —— 有效计数与灯同跳 ==")
    with Server("reclaim") as srv:
        st, rules = srv.post("/api/配网规", {"close_mode": "带动收口"})
        check("配网规定调带动收口", st == 200 and rules["close_mode"] == "带动收口", str(rules))

        _, base = srv.get("/api/核读廊/摘要")
        did, sid, cid = onboard_full(srv, "收口灯-F1", "NB-9301")
        _, mid = srv.get("/api/核读廊/摘要")
        check("入网满步后计数各+1", mid["有效凭证"] == base["有效凭证"] + 1 and mid["在线灯亮"] == base["在线灯亮"] + 1, f"{base}→{mid}")

        st, receipt = srv.post(f"/api/配网闸/{sid}/关闸")
        check("关闸成功(200)", st == 200, f"{st} {receipt}")
        check("回执写归档结果", receipt.get("archive_result") == "已入网归档·带动收口", str(receipt))
        check("回执灯对照亮→熄", receipt.get("灯对照") == {"前": "亮", "后": "熄"}, str(receipt))
        check("回执证对照原证清零", receipt.get("有效证对照") == {"前": [cid], "后": []}, str(receipt))

        w1 = snapshot(srv, did, sid)
        check("关闸后立刻读：灯已熄", w1["灯"] == "熄", str(w1))
        check("关闸后立刻读：证已收回", w1["有效证"] == [], str(w1))
        check("关闸后立刻读：待入网册退待入网", w1["入网态"] == "待入网", str(w1))
        check("有效计数与灯同跳（同屏可核）", w1["摘要"]["有效凭证"] == base["有效凭证"] and w1["摘要"]["在线灯亮"] == base["在线灯亮"], f"{w1['摘要']} vs {base}")
        check("不得亮灯有效证双花", not (w1["灯"] == "亮" and w1["有效证"]), str(w1))

        _, creds = srv.get("/api/凭证匣")
        mine = next(c for c in creds if c["id"] == cid)
        check("原证已收回且记收回时", mine["status"] == "已收回" and mine["revoked_at"], str(mine))

        rows = side_reads(srv, "带动收口关闸后")
        line = [r for r in rows["关闸行"] if r["ref_id"] == sid]
        check("核读廊关闸行：带动收口·灯证同跳", any("带动收口" in r["projection"] and "灯亮→熄" in r["projection"] and "有效证1→0" in r["projection"] for r in line), str(line))

        st, deny = srv.post("/api/轮换口/开轮换", {"device_id": did})
        check("带动收口路轮换口不再认原证(409)", st == 409, f"{st} {deny}")
        rows = side_reads(srv, "带动收口轮换被拒后")
        check("轮换口旁读无此设备新单", all(j["device_id"] != did for j in rows["轮换口"]), str(rows["轮换口"]))

        print("-- 边界：非已入网会话关闸走旧路，不与已入网再关闸混账")
        st, d2 = srv.post("/api/待入网册", {"name": "边界灯-F2", "serial": "NB-9302"})
        st, s2 = srv.post("/api/配网闸/开闸", {"device_id": d2["id"]})
        _, pre = srv.get("/api/核读廊/摘要")
        st, r2 = srv.post(f"/api/配网闸/{s2['id']}/关闸")
        check("非已入网关闸走旧路归档", st == 200 and r2.get("archive_result", "").startswith("旧路归档·非已入网"), str(r2))
        w2 = snapshot(srv, d2["id"], s2["id"])
        check("旧路关闸不动灯证", w2["灯"] == "熄" and w2["有效证"] == [], str(w2))
        check("旧路关闸不动有效计数与灯计数", w2["摘要"]["有效凭证"] == pre["有效凭证"] and w2["摘要"]["在线灯亮"] == pre["在线灯亮"], f"{w2['摘要']} vs {pre}")
        rows = side_reads(srv, "旧路关闸后")
        check("核读廊关闸行注明旧路", any(r["ref_id"] == s2["id"] and "旧路归档" in r["projection"] for r in rows["关闸行"]), str(rows["关闸行"]))

        print("  本臂结论：关闸后灯=熄、证=已收回（与只归档臂相反可核）")
    finish("夹具三·带动收口有效计数与灯同跳")


if __name__ == "__main__":
    main()
