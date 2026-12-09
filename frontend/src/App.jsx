import { useCallback, useEffect, useState } from 'react'

const tabs = ['片册厅', '线态板', '寄存墙', '对谈席', '节拍卷', '综合闸', '试炼单', '运行灯']

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

export default function App() {
  const [tab, setTab] = useState('片册厅')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [lines, setLines] = useState(null)
  const [regs, setRegs] = useState(null)
  const [wave, setWave] = useState(null)
  const [limits, setLimits] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [exportText, setExportText] = useState('')
  const [summary, setSummary] = useState(null)
  const [modeSnap, setModeSnap] = useState(null)

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const loadSummary = useCallback(async () => {
    // 页面与导出共用同一后端构造，保证字面同轮一致
    setSummary(await api('/api/summary'))
    setExportText((await api('/api/export/summary')).正文 || '')
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '运行灯' || name === '片册厅') await refreshStatus()
        if (name === '片册厅') {
          setCatalog(await api('/api/catalog'))
          await loadSummary()
        }
        if (name === '线态板' || name === '对谈席') {
          setLines(await api('/api/lines'))
          setWave(await api('/api/wave'))
        }
        if (name === '寄存墙') setRegs(await api('/api/regs'))
        if (name === '节拍卷') setWave(await api('/api/wave'))
        if (name === '综合闸') {
          const r = await api('/api/limits')
          setLimits(r.门槛)
        }
        if (name === '试炼单') {
          const d = await api('/api/drills')
          setDrills(d.试炼 || [])
        }
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus, loadSummary],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function runSim() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST' })
      setWave({ 节拍: r.仿真?.节拍 || [], 分档: r.仿真?.分档, 摘要: r.仿真?.日志摘要, 通过: r.仿真?.通过, 轮次: r.仿真?.轮次 })
      setLimits(r.门槛)
      setFlash(`第 ${r.仿真?.轮次} 轮 · ${r.仿真?.日志摘要 || '仿真完成'}（四档同拍）`)
      await refreshStatus()
      if (tab === '线态板' || tab === '对谈席') setLines(await api('/api/lines'))
      if (tab === '寄存墙') setRegs(await api('/api/regs'))
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setLimits(r.门槛)
      setFlash(`第 ${r.综合?.轮次} 轮 · ${r.综合?.说明 || '综合完成'}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', {
        method: 'POST',
        body: JSON.stringify({ 编号: code }),
      })
      const row = r.结果
      setDrillRows((prev) => {
        const rest = prev.filter((x) => x.编号 !== row.编号)
        return [...rest, row]
      })
      setFlash(`${row.标题} · 第 ${row.轮次} 轮同拍 · ${row.核对通过 ? '通过' : '未过'} · ${row.说明}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setLimits(r.门槛)
      setFlash(`整批试炼 · 第 ${r.轮次} 轮同拍 · 未过 ${r.未过条数} · 五面${r.五面?.同轮 ? '齐' : '不齐'}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function spotMode(mode) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api(`/api/mode?mode=${mode}`)
      setModeSnap(r)
      setFlash(`${r.档名}抽测 · 复用第 ${r.轮次} 轮快照，不重跑、不冲零档结论`)
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/export/summary')
      setExportText(r.正文 || '')
      setSummary(r)
      setFlash(r.整包通过 ? '片况摘要已导出 · 门闩齐绿' : '片况摘要已导出 · 仍有门闩未过')
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  const modeRows = regs?.分档 || wave?.分档 || []

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <h1>片从</h1>
          <span>串行从片观测台 · 装帧与寄存器门闩 · 五面同拍</span>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip">轮次 {status?.当前轮次 ?? 0}</span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
          <span className="chip">试炼 {status?.试炼次数 ?? 0}</span>
        </div>
      </header>

      <nav className="nav-rail">
        {tabs.map((name) => (
          <button key={name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>
            {name}
          </button>
        ))}
      </nav>

      <main className="main">
        {flash && <div className="flash">{flash}</div>}

        {tab === '片册厅' && (
          <section className="panel">
            <h2>片册厅</h2>
            <p className="lead">四套时序档从片实例与同轮片况摘要。页面摘要与导出接口同源。</p>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('片册厅')}>
                刷新片册
              </button>
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action" disabled={busy} onClick={exportSummary}>导出片况摘要</button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>编号</th><th>片名</th><th>时钟极性</th><th>采样相位</th>
                    <th>位宽</th><th>寄存器格</th><th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {(catalog?.实例 || []).map((p) => (
                    <tr key={p.编号}>
                      <td>{p.编号}</td><td>{p.片名}</td><td>{p.时钟极性}</td>
                      <td>{p.采样相位}</td><td>{p.位宽}</td><td>{p.寄存器格}</td><td>{p.说明}</td>
                    </tr>
                  ))}
                  {!catalog?.实例?.length && (
                    <tr><td colSpan={7} className="muted">暂无实例。</td></tr>
                  )}
                </tbody>
              </table>
            </div>
            {summary && (
              <div className="summary-head">
                片况摘要 · 仿真 R{summary.仿真轮次} / 综合 R{summary.综合轮次} ·{' '}
                <Badge ok={summary.整包通过} text={summary.整包通过 ? '整包通过' : '未齐'} />
              </div>
            )}
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}

        {tab === '线态板' && (
          <section className="panel">
            <h2>线态板</h2>
            <p className="lead">片选、时钟、串入串出与忙灯末态（第 {lines?.轮次 ?? '-'} 轮）。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('线态板')}>刷新线态</button>
            </div>
            <div className="wire-board">
              {[
                ['片选', lines?.片选], ['时钟', lines?.时钟], ['串入', lines?.串入],
                ['串出', lines?.串出], ['忙灯', lines?.忙],
              ].map(([k, v]) => (
                <div className="wire" key={k}>
                  <div className="name">{k}</div>
                  <div className="val">{v ?? '-'}</div>
                </div>
              ))}
            </div>
            <p className="lead" style={{ marginTop: '1rem' }}>
              仿真 {lines?.仿真通过 ? <Badge ok text="通过" /> : <Badge ok={false} text="未过或未跑" />}
            </p>
          </section>
        )}

        {tab === '寄存墙' && (
          <section className="panel">
            <h2>寄存墙</h2>
            <p className="lead">八格寄存器末值（第 {regs?.轮次 ?? '-'} 轮）。身份与版本只读，四档分档同拍。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => spotMode(1)}>一档抽测</button>
              <button className="action secondary" disabled={busy} onClick={() => spotMode(0)}>回到零档</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('寄存墙')}>刷新寄存</button>
            </div>
            <div className="kv">
              {[
                ['身份', regs?.身份], ['状态', regs?.状态], ['控制', regs?.控制], ['数据', regs?.数据],
                ['计数', regs?.计数], ['标志', regs?.标志], ['影子', regs?.影子], ['版本', regs?.版本],
              ].map(([k, v]) => (
                <div className="card" key={k}>
                  <div className="k">{k}</div>
                  <div className="v">{v ?? '-'}</div>
                </div>
              ))}
            </div>
            {modeSnap && (
              <div className="summary-head">
                {modeSnap.档名}抽测（复用第 {modeSnap.轮次} 轮，不重跑）：数据 {modeSnap.快照?.末态数据 ?? '-'} ·
                版本 {modeSnap.快照?.末态版本 ?? '-'} · 忙 {modeSnap.快照?.末态忙 ?? '-'}
              </div>
            )}
            <div className="scroll" style={{ marginTop: '1rem' }}>
              <table>
                <thead>
                  <tr><th>档</th><th>身份</th><th>数据</th><th>影子</th><th>版本</th><th>标志</th><th>忙</th></tr>
                </thead>
                <tbody>
                  {modeRows.map((d) => (
                    <tr key={d.时序档}>
                      <td>{d.档名}(mode{d.时序档})</td><td>{d.末态身份}</td><td>{d.末态数据}</td>
                      <td>{d.末态影子}</td><td>{d.末态版本}</td><td>{d.末态标志}</td><td>{d.末态忙}</td>
                    </tr>
                  ))}
                  {!modeRows.length && (
                    <tr><td colSpan={7} className="muted">尚无分档快照，先跑仿真。</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '对谈席' && (
          <section className="panel">
            <h2>对谈席</h2>
            <p className="lead">主端激励后的读写结果摘要（第 {wave?.轮次 ?? '-'} 轮）。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
            </div>
            <div className="kv">
              <div className="card"><div className="k">节拍行数</div><div className="v">{(wave?.节拍 || []).length}</div></div>
              <div className="card"><div className="k">覆盖时序档</div><div className="v">{(wave?.分档 || []).length}</div></div>
              <div className="card"><div className="k">仿真</div><div className="v">{wave?.通过 ? '通过' : '未过'}</div></div>
              <div className="card"><div className="k">摘要</div><div className="v" style={{ fontSize: '0.95rem' }}>{wave?.摘要 || '-'}</div></div>
            </div>
          </section>
        )}

        {tab === '节拍卷' && (
          <section className="panel">
            <h2>节拍卷</h2>
            <p className="lead">仿真节拍表（第 {wave?.轮次 ?? '-'} 轮），可纵览片选与寄存器随拍变化。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('节拍卷')}>刷新节拍</button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>节拍</th><th>时序档</th><th>片选</th><th>时钟</th><th>串入</th><th>串出</th>
                    <th>忙</th><th>身份</th><th>数据</th><th>标志</th><th>计数</th>
                  </tr>
                </thead>
                <tbody>
                  {(wave?.节拍 || []).slice(-80).map((r) => (
                    <tr key={r.节拍}>
                      <td>{r.节拍}</td><td>{r.时序档}</td><td>{r.片选}</td><td>{r.时钟}</td>
                      <td>{r.串入}</td><td>{r.串出}</td><td>{r.忙}</td><td>{r.身份}</td>
                      <td>{r.数据}</td><td>{r.标志}</td><td>{r.计数}</td>
                    </tr>
                  ))}
                  {!wave?.节拍?.length && (
                    <tr><td colSpan={11} className="muted">尚无节拍，先跑仿真。</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '综合闸' && (
          <section className="panel">
            <h2>综合闸</h2>
            <p className="lead">综合锁存检查与耗时门闩。五门须同轮可齐。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSynth}>跑综合</button>
              <button className="action" disabled={busy} onClick={runSim}>跑仿真</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('综合闸')}>刷新门闩</button>
            </div>
            <div className="kv">
              {Object.entries(limits || {}).map(([name, g]) => (
                <div className="card" key={name}>
                  <div className="k">{name} {g.通过 ? <Badge ok text="过" /> : <Badge ok={false} text="未过" />}</div>
                  <div className="v" style={{ fontSize: '0.92rem', fontWeight: 500 }}>
                    {g.说明}
                    {g.实际毫秒 != null ? ` · ${g.实际毫秒} ms` : ''}
                    {g.实际 != null && g.实际毫秒 == null ? ` · 实际 ${g.实际}` : ''}
                  </div>
                </div>
              ))}
              {!limits && <p className="muted">尚未拉取门闩。</p>}
            </div>
          </section>
        )}

        {tab === '试炼单' && (
          <section className="panel">
            <h2>试炼单</h2>
            <p className="lead">四项关键试炼与全套十二项，均在同一轮快照对拍，邻试炼不冲数据格结论。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runAllDrills}>跑全部试炼</button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('试炼单')}>刷新列表</button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr><th>编号</th><th>标题</th><th>说明</th><th>期望</th><th>结果</th><th>轮次</th><th></th></tr>
                </thead>
                <tbody>
                  {drills.map((d) => {
                    const hit = drillRows.find((x) => x.编号 === d.编号)
                    return (
                      <tr key={d.编号}>
                        <td>{d.编号}</td><td>{d.标题}</td><td>{d.说明}</td><td>{d.期望}</td>
                        <td>{hit ? <Badge ok={hit.核对通过} text={hit.核对通过 ? '通过' : '未过'} /> : <span className="muted">未跑</span>}</td>
                        <td>{hit?.轮次 ?? '-'}</td>
                        <td><button className="action secondary" disabled={busy} onClick={() => runDrill(d.编号)}>跑试炼</button></td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '运行灯' && (
          <section className="panel">
            <h2>运行灯</h2>
            <p className="lead">{status?.说明 || '服务计数与工具就绪。'}</p>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('运行灯')}>刷新运行灯</button>
              <button className="action" disabled={busy} onClick={exportSummary}>导出片况摘要</button>
            </div>
            <div className="kv">
              {[
                ['当前轮次', status?.当前轮次], ['仿真次数', status?.仿真次数], ['综合次数', status?.综合次数],
                ['试炼次数', status?.试炼次数], ['进程异常', status?.进程异常], ['实例数', status?.实例数],
              ].map(([k, v]) => (
                <div className="card" key={k}><div className="k">{k}</div><div className="v">{v ?? 0}</div></div>
              ))}
            </div>
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}
      </main>
    </div>
  )
}
