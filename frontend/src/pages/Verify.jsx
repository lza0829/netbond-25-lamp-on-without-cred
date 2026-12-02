import React, { useEffect, useState } from "react";
import { api } from "../api";

const LEDGER_SUM_LABELS = {
  回执总数: "回执总数",
  亮格锚定_成功留下: "亮格锚定·成功留下",
  灭格锚定_拒绝: "灭格锚定·拒绝",
  凭证对照_无格放行: "凭证对照·无格放行",
  回执后格子已迁移: "回执后格子已迁移",
  锚定格损坏: "锚定格损坏",
};

function CellTag({ bright }) {
  return (
    <span className={"tag " + (bright ? "on" : "off")}>
      {bright ? "亮格" : "灭格"}
    </span>
  );
}

export default function Verify() {
  const [rows, setRows] = useState([]);
  const [sum, setSum] = useState(null);
  const [lca, setLca] = useState(null);
  const [ledger, setLedger] = useState(null);
  const [devices, setDevices] = useState([]);
  const [deviceId, setDeviceId] = useState("");
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () =>
    Promise.all([
      api("/核读廊"),
      api("/核读廊/摘要"),
      api("/在线灯/LCA-10"),
      api("/核读廊/时刻账"),
      api("/待入网册"),
    ])
      .then(([r, s, g, lg, d]) => {
        setRows(r);
        setSum(s);
        setLca(g);
        setLedger(lg);
        setDevices(d);
        setDeviceId((cur) => cur || (d[0] ? String(d[0].id) : ""));
      })
      .catch((e) => setErr(String(e.message || e)));

  useEffect(() => {
    load();
  }, []);

  const refreshCells = async (targetId) => {
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      const body = targetId ? { device_id: Number(targetId) } : {};
      const out = await api("/核读廊/刷新格子", {
        method: "POST",
        body: JSON.stringify(body),
      });
      const cells = out["刷新"] || [];
      const off = cells.filter((c) => !c["亮"]).length;
      setNotice(
        targetId
          ? `已为本台追加 1 格：${cells[0] && cells[0]["projection"]}`
          : `已刷新整条廊：追加 ${cells.length} 格（灭格 ${off}、亮格 ${cells.length - off}）。刷新只追加格子，不拨灯、不改回执。`
      );
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const currentRows = rows.filter((r) => r["当前格子"]);
  const historyRows = rows.filter((r) => !r["当前格子"]);
  const ledgerRows = (ledger && ledger["时刻账"]) || [];
  const ledgerBad = ledger && ledger["闸"] && ledger["闸"] !== "通过";

  return (
    <>
      <div className="panel">
        <h2>核读廊 · 格子</h2>
        <p className="caption">
          一步的成败只对应推进一步那一刻的唯一格子。「刷新廊」是独立动作：只追加一格新投影，
          不拨灯页面、不补凭证、不改握手回执；回执锚定的格子事后被盖过也原样留着。
        </p>
        <div className="row">
          <select
            value={deviceId}
            onChange={(e) => setDeviceId(e.target.value)}
            aria-label="选择设备"
          >
            {devices.map((d) => (
              <option key={d.id} value={d.id}>
                设备{d.id} · {d.name || d.serial || ""}
              </option>
            ))}
          </select>
          <button
            className="ghost"
            disabled={busy || !deviceId}
            onClick={() => refreshCells(deviceId)}
          >
            {busy ? "刷新中…" : "刷新此台格子"}
          </button>
          <button disabled={busy} onClick={() => refreshCells(null)}>
            {busy ? "刷新中…" : "刷新整条廊"}
          </button>
          <button className="ghost" onClick={load}>
            重读廊面
          </button>
        </div>
        {notice && <div className="notice">{notice}</div>}
        {err && <div className="err">{err}</div>}
        {sum && (
          <div className="stats">
            {Object.entries(sum).map(([k, v]) => (
              <div className="stat" key={k}>
                <span>{k}</span><b>{v}</b>
              </div>
            ))}
          </div>
        )}
        {lca && (
          <div className="stats">
            <div className="stat"><span>LCA 夹具</span><b>{lca.夹具}</b></div>
            <div className="stat"><span>听法</span><b>{lca.听法}</b></div>
            <div className="stat"><span>无证稳定亮账</span><b>{lca.无证稳定亮账}</b></div>
            <div className="stat">
              <span>灯权闸（LCA-10）</span>
              <b className={lca.闸 === "打回：存在未获许可的无证稳定亮" ? "bad" : ""}>{lca.闸}</b>
            </div>
          </div>
        )}

        <h3 className="sub-h">每台当前格子（先看格子）</h3>
        <div className="table-scroll">
          <table>
            <thead>
              <tr><th>设备</th><th>当前格子</th><th>亮灭</th><th>有效列</th><th>灯页面</th><th>格子时刻</th></tr>
            </thead>
            <tbody>
              {currentRows.map((r) => (
                <tr key={`cur-${r.ref_id}`}>
                  <td className="mono">{r.ref_id}</td>
                  <td className="cell-text">{r.projection}</td>
                  <td><CellTag bright={!!r["格子亮"]} /></td>
                  <td className="mono">{r["有效列"]}</td>
                  <td>{r["灯页"]}</td>
                  <td className="mono">{r.at}</td>
                </tr>
              ))}
              {currentRows.length === 0 && (
                <tr><td colSpan={6} className="muted-text">廊上还没有格子读数，点「刷新整条廊」追加第一格。</td></tr>
              )}
            </tbody>
          </table>
        </div>

        <h3 className="sub-h">廊上投影流水（持久化，倒序）</h3>
        <div className="table-scroll">
          <table>
            <thead><tr><th>编号</th><th>种类</th><th>引用</th><th>投影</th><th>时间</th></tr></thead>
            <tbody>
              {historyRows.map((r) => (
                <tr key={r.id}>
                  <td className="mono">{r.id}</td>
                  <td>{r.kind}</td>
                  <td className="mono">{r.ref_id}</td>
                  <td className="cell-text">{r.projection}</td>
                  <td className="mono">{r.at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel ledger-panel">
        <h2>格子时刻账 · 一步对一个时刻</h2>
        <p className="caption">{ledger ? ledger["口径"] : "正在读取时刻账…"}</p>
        {ledger && (
          <>
            <div className="row">
              <span className={"pill " + (ledgerBad ? "bad" : "")}>
                时刻账闸：{ledger["闸"]}
              </span>
            </div>
            <div className="stats">
              {Object.entries(ledger["汇总"] || {}).map(([k, v]) => (
                <div className="stat" key={k}>
                  <span>{LEDGER_SUM_LABELS[k] || k}</span>
                  <b className={k === "锚定格损坏" && v ? "bad" : ""}>{v}</b>
                </div>
              ))}
            </div>
            <div className="table-scroll">
              <table className="ledger-table">
                <thead>
                  <tr>
                    <th>回执</th><th>设备</th><th>步</th><th>结果</th>
                    <th>放行锚定的格子</th><th>锚格时刻</th>
                    <th>廊上当前格子</th><th>迁移</th>
                    <th>有效列</th><th>灯页</th><th>锚可核</th>
                  </tr>
                </thead>
                <tbody>
                  {ledgerRows.map((r) => (
                    <tr key={r["回执id"]}>
                      <td className="mono">#{r["回执id"]}</td>
                      <td className="mono">{r["设备id"]}</td>
                      <td className="mono">{r["步号"]}</td>
                      <td>
                        <span className={"pill" + (r["回执结果"] === "失败" ? " bad" : "")}>
                          {r["回执结果"]}
                        </span>
                      </td>
                      <td>
                        <div className="cell-text">
                          <CellTag bright={r["锚定格子亮"]} />{" "}
                          {r["锚定格子"] || <span className="muted-text">无锚格（旧回执）</span>}
                        </div>
                        <div className="cell-id mono">格子#{r["锚定格子id"] ?? "—"}</div>
                      </td>
                      <td className="mono">{r["锚定格子时刻"] || "—"}</td>
                      <td>
                        <div className="cell-text">{r["当前格子"] || "（无）"}</div>
                        <div className="cell-id mono">格子#{r["当前格子id"] ?? "—"}</div>
                      </td>
                      <td>
                        {r["格子已迁移"]
                          ? <span className="pill warn-pill">已迁移</span>
                          : <span className="pill">同一格</span>}
                      </td>
                      <td className="mono">{r["有效列"]}</td>
                      <td>{r["灯页"]}</td>
                      <td>{r["锚定格可核"] ? <span className="ok-text">✓</span> : <span className="bad-text">✗</span>}</td>
                    </tr>
                  ))}
                  {ledgerRows.length === 0 && (
                    <tr><td colSpan={11} className="muted-text">还没有握手回执；去「握手轨」推进一步后，这里会出现每条回执锚定的格子时刻。</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </>
  );
}
