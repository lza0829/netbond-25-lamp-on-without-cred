import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Lamps() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [deviceId, setDeviceId] = useState("");
  const [err, setErr] = useState("");
  const [ledger, setLedger] = useState(null);
  const load = () => Promise.all([api("/在线灯"), api("/待入网册"), api("/在线灯/灯证裁判")])
    .then(([l, d, g]) => { setRows(l); setDevices(d); setLedger(g); if (!deviceId && d[0]) setDeviceId(String(d[0].id)); })
    .catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const ledgerById = Object.fromEntries((ledger || []).map((r) => [String(r.device_id), r]));
  return (
    <div className="panel">
      <h2>在线灯</h2>
      {ledger && (
        <p className="mono">
          听法：{ledger[0] ? ledger[0].arm : "-"} · 无证稳定亮须由听法裁决，缺 LCA 旁证即打回
        </p>
      )}
      <div className="row">
        <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)}>
          {devices.map((d) => <option key={d.id} value={d.id}>{d.id} · {d.name}</option>)}
        </select>
        <button onClick={() => api("/在线灯/拨灯", { method: "POST", body: JSON.stringify({ device_id: Number(deviceId), lamp: "亮" }) }).then(load).catch((e) => setErr(String(e.message || e)))}>拨亮</button>
        <button className="ghost" onClick={() => api("/在线灯/拨灯", { method: "POST", body: JSON.stringify({ device_id: Number(deviceId), lamp: "熄" }) }).then(load).catch((e) => setErr(String(e.message || e)))}>拨熄</button>
      </div>
      {err && <div className="err">{err}</div>}
      <table>
        <thead><tr><th>编号</th><th>设备</th><th>灯</th><th>有效计数</th><th>灯证一致</th><th>无证稳定亮</th><th>更新</th></tr></thead>
        <tbody>
          {rows.map((r) => {
            const g = ledgerById[String(r.device_id)] || {};
            const bad = g["无证稳定亮"] && !g["独立许可"];
            return (
              <tr key={r.id}>
                <td className="mono">{r.id}</td>
                <td className="mono">{r.device_id}</td>
                <td><span className={"pill" + (r.lamp === "熄" ? " bad" : "")}>{r.lamp}</span></td>
                <td className="mono">{g.valid_cred ?? "-"}</td>
                <td><span className={"pill" + (g["灯证一致"] === false ? " bad" : "")}>{String(g["灯证一致"])}</span></td>
                <td><span className={"pill" + (bad ? " bad" : "")}>{bad ? "是" : "否"}</span></td>
                <td className="mono">{r.updated_at}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
