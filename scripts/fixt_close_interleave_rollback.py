"""夹具一：关闸与拨亮交错半截 —— 半截关闸必须退回关闸前可核水位。

带动收口臂下：
  A. 关闸与拨亮交错（X-Test-Fault: lamp_race）半截打断 → 409，灯/证/归档态/入网态回水位，
     脏态从核读廊关闸行与回退痕两侧同刷翻出；
  B. 归档后崩溃（crash_after_archive）→ 同样回水位；
  C. 真实并发：关闸与拨亮同发，尘埃落定后不得留下亮灯+有效证双花。
"""
from __future__ import annotations

import threading

from harness import Server, check, finish, onboard_full, side_reads, snapshot


def expect_watermark(srv, did, sid, w0, tag):
    w = snapshot(srv, did, sid)
    check(f"{tag} 会话回到已入网且未写归档", w["会话状态"] == "已入网" and w["归档结果"] is None, str(w))
    check(f"{tag} 在线灯回到关闸前(亮)", w["灯"] == w0["灯"] == "亮", str(w))
    check(f"{tag} 有效证回到关闸前水位", w["有效证"] == w0["有效证"], f"{w['有效证']} vs {w0['有效证']}")
    check(f"{tag} 待入网册入网态不动", w["入网态"] == w0["入网态"] == "已入网", str(w))
    check(f"{tag} 摘要计数回水位", w["摘要"] == w0["摘要"], f"{w['摘要']} vs {w0['摘要']}")


def expect_abort_trail(srv, sid, frag, tag):
    rows = side_reads(srv, tag)
    close_rows = [r for r in rows["关闸行"] if r["ref_id"] == sid]
    check(f"{tag} 核读廊关闸行翻出半截脏态", any(frag in r["projection"] and "已回滚" in r["projection"] for r in close_rows), str(close_rows))
    marks = [m for m in rows["回退痕"] if m["session_id"] == sid and m["kind"] == "关闸半截回滚"]
    check(f"{tag} 回退痕同刷关闸半截回滚", len(marks) == 1, str(rows["回退痕"]))


def main():
    print("== 夹具一：关闸与拨亮交错半截 / 半截关闸回滚（带动收口臂）==")
    with Server("interleave") as srv:
        st, rules = srv.post("/api/配网规", {"close_mode": "带动收口"})
        check("配网规定调带动收口", st == 200 and rules["close_mode"] == "带动收口", str(rules))

        print("-- A. 关闸与拨亮交错半截打断")
        did, sid, cid = onboard_full(srv, "交错灯-D1", "NB-9001")
        w0 = snapshot(srv, did, sid)
        st, body = srv.post(f"/api/配网闸/{sid}/关闸", headers={"X-Test-Fault": "lamp_race"})
        check("交错半截关闸被拒(409)", st == 409, f"{st} {body}")
        expect_watermark(srv, did, sid, w0, "A")
        expect_abort_trail(srv, sid, "拨亮交错", "A")

        print("-- B. 归档后崩溃半截")
        did2, sid2, _ = onboard_full(srv, "崩溃灯-D2", "NB-9002")
        w0b = snapshot(srv, did2, sid2)
        st, body = srv.post(f"/api/配网闸/{sid2}/关闸", headers={"X-Test-Fault": "crash_after_archive"})
        check("归档后崩溃被拒(409)", st == 409, f"{st} {body}")
        expect_watermark(srv, did2, sid2, w0b, "B")
        expect_abort_trail(srv, sid2, "归档后崩溃", "B")

        print("-- C. 真实并发：关闸与拨亮同发，收敛后无双花")
        for i in range(3):
            didc, sidc, _ = onboard_full(srv, f"并发灯-C{i}", f"NB-91{i:02d}")
            out = {}

            def do_close():
                out["close"] = srv.post(f"/api/配网闸/{sidc}/关闸")

            def do_lamp():
                out["lamp"] = srv.post("/api/在线灯/拨灯", {"device_id": didc, "lamp": "亮"})

            ts = [threading.Thread(target=do_close), threading.Thread(target=do_lamp)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            check(f"C{i} 关闸与拨亮各自成账", out["close"][0] == 200 and out["lamp"][0] == 200, str(out))
            w = snapshot(srv, didc, sidc)
            check(f"C{i} 会话已关闸且归档写讫", w["会话状态"] == "已关闸" and w["归档结果"] == "已入网归档·带动收口", str(w))
            check(f"C{i} 不得亮灯有效证双花", not (w["灯"] == "亮" and w["有效证"]), str(w))
            rows = side_reads(srv, f"C{i}")
            check(f"C{i} 核读廊关闸行在册", any(r["ref_id"] == sidc and "归档已写" in r["projection"] for r in rows["关闸行"]), str(rows["关闸行"]))

    finish("夹具一·关闸与拨亮交错半截")


if __name__ == "__main__":
    main()
