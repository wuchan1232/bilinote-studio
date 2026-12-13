import { useEffect, useMemo, useState } from 'react'
import toast from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import { getCompanionConfig, updateCompanionConfig, rotateCompanionToken, type CompanionConfig } from '@/services/companion'
import { renderQrSvg } from '@/utils/qrSvg'

const label = (item: { ip: string; kind: string }) =>
  `${item.kind === 'tailscale' ? 'Tailscale' : item.kind === 'lan' ? '局域网' : '本机'} · ${item.ip}`
const copy = async (value: string) => {
  try { await navigator.clipboard.writeText(value); toast.success('已复制，请勿分享给他人') }
  catch { toast.error('复制失败，请手动复制') }
}
function paired(cfg: CompanionConfig) {
  if (!cfg.enabled || !cfg.running || !/^bnm_[a-f0-9]{48}$/.test(cfg.token)) return []
  return cfg.urls.filter(row => /^\d{1,3}(?:\.\d{1,3}){3}$/.test(row.ip)
    && row.api_base === `http://${row.ip}:${cfg.port}` && row.url === `${row.api_base}/mobile.html#token=${cfg.token}`)
}
export default function MobileCompanionSettings() {
  const [cfg, setCfg] = useState<CompanionConfig | null>(null)
  const [host, setHost] = useState('')
  const [port, setPort] = useState('38490')
  const [active, setActive] = useState('')
  const [shown, setShown] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const adopt = (next: CompanionConfig) => {
    setCfg(next)
    setHost(next.bind_host === '0.0.0.0' ? '' : next.bind_host)
    setPort(String(next.port))
    setActive(paired(next)[0]?.ip || '')
    setShown(false)
  }
  useEffect(() => {
    let live = true
    void getCompanionConfig().then(next => { if (live) adopt(next) }).catch(() => {
      if (live) setError('无法读取配对设置，请在桌面安全模式下重试。')
    })
    return () => { live = false }
  }, [])
  const change = async (action: () => Promise<CompanionConfig>) => {
    if (busy) return
    setBusy(true)
    setShown(false)
    setError('')
    try {
      adopt(await action())
    } catch {
      try { adopt(await getCompanionConfig()) } catch { setCfg(null) }
      setError('未能确认更改，请检查端口与服务状态后重试。')
    } finally { setBusy(false) }
  }
  const urls = cfg ? paired(cfg) : []
  const current = urls.find(row => row.ip === active)
  const qr = useMemo(() => current ? 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(renderQrSvg(current.url)) : '', [current])
  const options = (cfg?.interfaces || []).map(row => ({ value: row.ip, label: label(row) }))
  if (host && !options.some(o => o.value === host)) options.push({ value: host, label: host })
  const validPort = /^\d{4,5}$/.test(port) && +port >= 1024 && +port <= 65535 && +port !== 8483
  return <>
    <div className="settings-row"><div><h2>手机伴侣服务</h2>
      <p>默认关闭。仅在可信网络使用，局域网 HTTP 不加密。配对后可阅读与刷卡。</p></div>
      <ChoiceSelect label="手机伴侣服务" disabled={busy || !cfg} value={cfg?.enabled ? 'on' : 'off'}
        options={[{ value: 'off', label: '关闭' }, { value: 'on', label: '开启' }]}
        onChange={v => { if (v === 'on' && !window.confirm('开启后会在所选网络监听，自动模式会监听全部网卡。确定开启？')) return
          void change(() => updateCompanionConfig({ enabled: v === 'on' })) }} /></div>
    {cfg?.enabled && <>
      <div className="settings-row"><div><h2>监听地址</h2><p>{cfg.running ? '运行中' : '未运行，请检查地址和端口'}</p></div>
        <div className="settings-row-group" style={{ flexWrap: 'wrap' }}>
          <ChoiceSelect label="监听地址" disabled={busy} value={host || 'auto'} onChange={v => setHost(v === 'auto' ? '' : v)}
            options={[{ value: 'auto', label: '自动 · 全部网卡' }, ...options]} />
          <input aria-label="手机伴侣端口" type="number" min={1024} max={65535} value={port} disabled={busy}
            onChange={e => setPort(e.target.value)} />
          <button type="button" disabled={busy || !validPort} onClick={() => void change(() =>
            updateCompanionConfig({ enabled: true, bind_host: host, port: +port }))}>应用</button>
        </div></div>
      {!validPort && <p role="alert" className="organizer-error">请输入 1024–65535 之间的可用端口，不能使用 8483。</p>}
      {!busy && current && <>
        <div className="settings-row"><div><h2>扫码配对</h2><p>{current.api_base}/mobile.html</p>
          <p>{current.kind === 'loopback' ? '仅本机可访问，请切换到局域网地址。' : '二维码与配对链接含令牌，请勿公开。'}</p></div>
          <ChoiceSelect label="配对地址" value={active} onChange={setActive}
            options={urls.map(row => ({ value: row.ip, label: label(row) }))} /></div>
        <div className="settings-row" style={{ flexWrap: 'wrap', gap: 12 }}>
          <img width="196" height="196" alt="手机伴侣配对二维码" src={qr} />
          <div><button type="button" onClick={() => void copy(current.url)}>复制配对链接</button></div></div>
        <div className="settings-row"><div><h2>配对令牌</h2><p>重置后旧设备需重新配对。</p></div>
          <div className="settings-row-group" style={{ flexWrap: 'wrap' }}>
            <input aria-label="配对令牌" readOnly type={shown ? 'text' : 'password'} autoComplete="off" value={cfg.token} />
            <button type="button" onClick={() => setShown(!shown)}>{shown ? '隐藏' : '显示'}</button>
            <button type="button" onClick={() => void copy(cfg.token)}>复制令牌</button>
            <button type="button" onClick={() => { if (window.confirm('重置令牌并断开旧设备？')) void change(rotateCompanionToken) }}>重置</button>
          </div></div>
      </>}
      {!busy && !current && <p role="status">当前没有可用配对地址，请检查网卡与监听设置。</p>}
    </>}
    {error && <p className="organizer-error" role="alert">{error}</p>}
  </>
}
