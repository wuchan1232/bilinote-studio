import { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import ChoiceSelect from '@/components/ChoiceSelect'
import {
  getExtensionPairing,
  normalizeExtensionIdInput,
  rotateExtensionPairingToken,
  updateExtensionPairing,
  type ExtensionPairingConfig,
} from '@/services/extension'

const errorText = (error: unknown, fallback: string) =>
  (error as { msg?: string; message?: string })?.msg || (error as Error)?.message || fallback

export default function ExtensionPairingSettings() {
  const [config, setConfig] = useState<ExtensionPairingConfig | null>(null)
  const [idsInput, setIdsInput] = useState('')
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

  return (
    <>
      <div className="settings-row">
        <div>
          <h2>浏览器扩展配对</h2>
          <p>默认关闭；仅开启后允许已配对扩展在本地提交视频与查重，无法访问密钥与删除接口</p>
        </div>
        <ChoiceSelect
          label="浏览器扩展配对"
          disabled={!loaded || busy}
          value={config?.enabled ? 'on' : 'off'}
          onChange={value => void handleToggle(value)}
          options={[
            { value: 'off', label: '关闭（默认）' },
            { value: 'on', label: '开启' },
          ]}
        />
      </div>

      {config?.enabled && (
        <>
          <div className="settings-row">
            <div>
              <h2>扩展 ID 白名单</h2>
              <p>从扩展弹窗复制 32 位扩展 ID 并填入此处（多个用逗号分隔）</p>
            </div>
            <div className="settings-row-group">
              <input
                aria-label="已配对浏览器扩展 ID"
                placeholder="粘贴 32 位扩展 ID 或 chrome-extension://..."
                disabled={busy}
                value={idsInput}
                onChange={event => {
                  setIdsInput(event.target.value)
                  if (error) setError(null)
                }}
              />
              <button
                type="button"
                disabled={busy || !idsDirty}
                onClick={() => void handleSaveIds()}
              >
                保存
              </button>
            </div>
          </div>

          <div className="settings-row">
            <div>
              <h2>配对令牌</h2>
              <p>本地接口：{config.api_base_hint || 'http://127.0.0.1:38484'}</p>
            </div>
            <div className="settings-row-group">
              <input
                aria-label="扩展配对令牌"
                readOnly
                value={config.token || ''}
                onFocus={event => event.currentTarget.select()}
              />
              <button
                type="button"
                disabled={busy || !config.token}
                onClick={() => void copyText(config.token, '配对令牌')}
              >
                复制令牌
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleRotate()}
              >
                重置
              </button>
            </div>
          </div>
        </>
      )}

      {error && <p className="organizer-error" role="alert">{error}</p>}
    </>
  )
}
