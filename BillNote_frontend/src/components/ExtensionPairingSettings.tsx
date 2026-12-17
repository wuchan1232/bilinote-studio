import { useEffect, useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import toast from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import {
  getExtensionPairing,
  normalizeExtensionIdInput,
  registerExtensionNativeHost,
  rotateExtensionPairingToken,
  unregisterExtensionNativeHost,
  updateExtensionPairing,
  type ExtensionPairingConfig,
} from '@/services/extension'

const errorText = (error: unknown, fallback: string) =>
  (error as { msg?: string; message?: string })?.msg || (error as Error)?.message || fallback

export default function ExtensionPairingSettings() {
  const [config, setConfig] = useState<ExtensionPairingConfig | null>(null)
  const [idsInput, setIdsInput] = useState('')
  const [showToken, setShowToken] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    void getExtensionPairing()
      .then(data => {
        if (!live) return
        setConfig(data)
        setIdsInput((data.allowed_extension_ids || []).join(', '))
      })
      .catch((err: unknown) => {
        if (!live) return
        const code = (err as { code?: number; response?: { status?: number } })?.code
          ?? (err as { response?: { status?: number } })?.response?.status
        if (code === 403) {
          setError('浏览器扩展配对管理仅在桌面安全模式（启用会话令牌）下开放。')
        } else {
          setError('浏览器扩展配对设置读取失败，请重新打开设置后重试。')
        }
      })
    return () => { live = false }
  }, [])

  const applyConfig = (next: ExtensionPairingConfig) => {
    setConfig(next)
    setIdsInput((next.allowed_extension_ids || []).join(', '))
  }

  const handleToggle = async (value: string) => {
    const enabled = value === 'on'
    setBusy(true)
    setError(null)
    try {
      const next = await updateExtensionPairing({ enabled })
      applyConfig(next)
      toast.success(enabled ? '已开启浏览器扩展配对' : '已关闭浏览器扩展配对')
    } catch (err) {
      setError(errorText(err, '更新扩展配对开关失败'))
    } finally {
      setBusy(false)
    }
  }

  const handleSaveIds = async () => {
    const parsed = normalizeExtensionIdInput(idsInput)
    if (parsed.invalid.length > 0) {
      setError(`扩展 ID 格式无效：${parsed.invalid.join('、')}（需为 32 位小写字母 a-p）`)
      return
    }
    if (parsed.ids.length > 5) {
      setError('最多允许配对 5 个浏览器扩展 ID')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const next = await updateExtensionPairing({ allowed_extension_ids: parsed.ids })
      applyConfig(next)
      toast.success('已保存扩展白名单')
    } catch (err) {
      setError(errorText(err, '保存扩展 ID 失败'))
    } finally {
      setBusy(false)
    }
  }

  const handleRotate = async () => {
    setBusy(true)
    setError(null)
    try {
      const next = await rotateExtensionPairingToken()
      applyConfig(next)
      toast.success('已重置配对令牌，旧令牌立即失效')
    } catch (err) {
      setError(errorText(err, '重置配对令牌失败'))
    } finally {
      setBusy(false)
    }
  }

  const handleRegisterNative = async () => {
    setBusy(true)
    setError(null)
    try {
      const next = await registerExtensionNativeHost()
      applyConfig(next)
      toast.success('已启用 Chrome / Edge 免配直连')
    } catch (err) {
      setError(errorText(err, '注册浏览器免配直连失败'))
    } finally {
      setBusy(false)
    }
  }

  const handleUnregisterNative = async () => {
    setBusy(true)
    setError(null)
    try {
      const next = await unregisterExtensionNativeHost()
      applyConfig(next)
      toast.success('已取消浏览器免配直连注册')
    } catch (err) {
      setError(errorText(err, '取消免配直连失败'))
    } finally {
      setBusy(false)
    }
  }

  const copyText = async (value: string, label: string) => {
    if (!value) return
    try {
      await navigator.clipboard.writeText(value)
      toast.success(`已复制${label}`)
    } catch {
      toast.error(`复制${label}失败，请手动复制`)
    }
  }

  const loaded = config !== null
  const savedIdsJoined = (config?.allowed_extension_ids || []).join(', ')
  const idsDirty = loaded && idsInput.trim() !== savedIdsJoined.trim()
  const apiBase = config?.api_base_hint || 'http://127.0.0.1:38484'
  const pairingCode = config?.token ? `${apiBase}|${config.token}` : ''
  const nativeHost = config?.native_host

  return (
    <>
      {nativeHost?.supported && (
        <div className="settings-row">
          <div>
            <h2>免配直连（Chrome / Edge）</h2>
            <p>
              {nativeHost.registered
                ? '已注册系统通道，加载浏览器扩展后自动连接'
                : '注册本机通道后，浏览器扩展无需手动填端口与令牌'}
            </p>
          </div>
          <div className="settings-row-group">
            {nativeHost.registered ? (
              <>
                <span className="settings-inline-badge is-ok">已启用</span>
                <button
                  type="button"
                  className="settings-button is-quiet"
                  disabled={!loaded || busy}
                  onClick={() => void handleRegisterNative()}
                >
                  重新注册
                </button>
                <button
                  type="button"
                  className="settings-button is-quiet"
                  disabled={!loaded || busy}
                  onClick={() => void handleUnregisterNative()}
                >
                  取消注册
                </button>
              </>
            ) : (
              <button
                type="button"
                className="settings-button is-primary"
                disabled={!loaded || busy}
                onClick={() => void handleRegisterNative()}
              >
                启用免配直连
              </button>
            )}
          </div>
        </div>
      )}

      <div className="settings-row">
        <div>
          <h2>浏览器扩展接入</h2>
          <p>开启后允许已授权扩展提交视频与查重</p>
        </div>
        <ChoiceSelect
          label="浏览器扩展接入"
          disabled={!loaded || busy}
          value={config?.enabled ? 'on' : 'off'}
          onChange={value => void handleToggle(value)}
          options={[
            { value: 'off', label: '关闭' },
            { value: 'on', label: '开启' },
          ]}
        />
      </div>

      {config?.enabled && (
        <details className="settings-search-advanced">
          <summary>手动配对码与扩展白名单</summary>
          <div className="settings-subblock">
            <div className="settings-subblock-head">
              <h2>扩展 ID 白名单</h2>
              <p>已默认兼容官方固定 ID；自定义构建可追加（逗号分隔）</p>
            </div>
            <div className="settings-subblock-controls">
              <input
                className="settings-mono-input"
                aria-label="已配对浏览器扩展 ID"
                placeholder="粘贴 32 位扩展 ID"
                disabled={busy}
                value={idsInput}
                onChange={event => {
                  setIdsInput(event.target.value)
                  if (error) setError(null)
                }}
              />
              <button
                type="button"
                className="settings-button is-primary settings-button-sm"
                disabled={busy || !idsDirty}
                onClick={() => void handleSaveIds()}
              >
                保存
              </button>
            </div>
          </div>

          <div className="settings-subblock">
            <div className="settings-subblock-head">
              <h2>配对码与令牌</h2>
              <p>本机接口：{apiBase}</p>
            </div>
            <div className="settings-subblock-controls">
              <div className="settings-secret-field">
                <input
                  className="settings-mono-input"
                  type={showToken ? 'text' : 'password'}
                  aria-label="扩展配对令牌"
                  readOnly
                  value={config.token || ''}
                  onFocus={event => {
                    if (showToken) event.currentTarget.select()
                  }}
                />
                <button
                  type="button"
                  className="settings-secret-toggle"
                  aria-label={showToken ? '隐藏配对令牌' : '显示配对令牌'}
                  title={showToken ? '隐藏' : '显示'}
                  disabled={!config.token}
                  onClick={() => setShowToken(prev => !prev)}
                >
                  {showToken ? <EyeOff size={14} /> : <Eye size={14} />}
                </button>
              </div>
              <button
                type="button"
                className="settings-button is-primary settings-button-sm"
                disabled={busy || !pairingCode}
                onClick={() => void copyText(pairingCode, '一键配对码')}
              >
                复制配对码
              </button>
              <button
                type="button"
                className="settings-button settings-button-sm"
                disabled={busy || !config.token}
                onClick={() => void copyText(config.token, '配对令牌')}
              >
                复制令牌
              </button>
              <button
                type="button"
                className="settings-button is-quiet settings-button-sm"
                disabled={busy}
                onClick={() => void handleRotate()}
              >
                重置
              </button>
            </div>
          </div>
        </details>
      )}

      {error && <p className="organizer-error" role="alert">{error}</p>}
    </>
  )
}
