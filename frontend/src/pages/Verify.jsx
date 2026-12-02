import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Verify() {
  const [rows, setRows] = useState([]);
  const [sum, setSum] = useState(null);
  const [lca, setLca] = useState(null);
  const [err, setErr] = useState("");
  const load = () => Promise.all([api("/核读廊"), api("/核读廊/摘要"), api("/在线灯/LCA-10")])
    .then(([r, s, g]) => { setRows(r); setSum(s); setLca(g); })
    .catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  return (
    <div className="panel">
      <h2>核读廊</h2>
      {sum && (
        <div className="stats">
          {Object.entries(sum).map(([k, v]) => (
            <div className="stat" key={k}><span>{k}</span><b>{v}</b></div>
          ))}
        </div>
      )}
      {lca && (
        <div className="stats">
          <div className="stat"><span>LCA 夹具</span><b>{lca.夹具}</b></div>
          <div className="stat"><span>听法</span><b>{lca.听法}</b></div>
          <div className="stat"><span>无证稳定亮账</span><b>{lca.无证稳定亮账}</b></div>
          <div className="stat"><span>闸</span><b className={lca.闸 === "打回：存在未获许可的无证稳定亮" ? "bad" : ""}>{lca.闸}</b></div>
        </div>
      )}
      {err && <div className="err">{err}</div>}
      <table>
        <thead><tr><th>编号</th><th>种类</th><th>引用</th><th>投影</th><th>时间</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="mono">{r.id}</td>
              <td>{r.kind}</td>
              <td className="mono">{r.ref_id}</td>
              <td>{r.projection}</td>
              <td className="mono">{r.at}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
