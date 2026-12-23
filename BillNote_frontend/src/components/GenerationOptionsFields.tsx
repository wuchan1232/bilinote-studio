import type { GenerationOptions, GenerationPrice } from '@/services/generationRuns'
import { CHUNK_PRESETS, chunkPresetOf, normalizeGenerationOptions } from '@/utils/generationOptions'
import ChoiceSelect from '@/components/ChoiceSelect'
import './generation-details.css'

export default function GenerationOptionsFields({ value, onChange, disabled = false, sourceLocked = false, compactMode = false }: {
  value: GenerationOptions; onChange: (value: GenerationOptions) => void; disabled?: boolean; sourceLocked?: boolean; compactMode?: boolean
}) {
  const update = (patch: Partial<GenerationOptions>) => onChange({ ...value, ...patch })
  const numberField = (key: 'temperature' | 'max_output_tokens' | 'chunk_seconds' | 'chunk_text_chars' | 'max_requests' | 'retry_attempts' | 'service_unavailable_retry_attempts', label: string, min: number, max: number, nullable = false, step = 1) => <label key={key}>{label}<input aria-label={label} type="number" min={min} max={max} step={step} value={value[key] ?? ''} placeholder={nullable ? '自动' : undefined} disabled={disabled || (sourceLocked && ['chunk_seconds', 'chunk_text_chars'].includes(key))} onChange={event => onChange({ ...value, [key]: event.target.value === '' && nullable ? null : Number(event.target.value) })} onBlur={() => update({ [key]: normalizeGenerationOptions(value)[key] })} /></label>
  const price = value.price
  const updatePrice = (patch: Partial<GenerationPrice>) => update({ price: { ...price!, ...patch } })
  const reasoningField = (
    <label>
      思考等级
      <ChoiceSelect
        label="生成思考等级"
        disabled={disabled}
        value={value.reasoning_effort}
        onChange={effort => update({ reasoning_effort: effort as GenerationOptions['reasoning_effort'] })}
        options={[['auto', '自动'], ['none', '关闭'], ['low', '低'], ['medium', '中'], ['high', '高'], ['max', '最高']].map(([key, label]) => ({ value: key, label }))}
      />
    </label>
  )
  const chunkPreset = chunkPresetOf(value)
  const chunkPresetField = (
    <label>
      分段策略
      <ChoiceSelect
        label="生成分段策略"
        disabled={disabled || sourceLocked}
        value={chunkPreset}
        onChange={preset => {
          if (preset === 'long' || preset === 'conservative') update({ ...CHUNK_PRESETS[preset] })
        }}
        options={[
          { value: 'long', label: '长上下文（30 分钟 / 3 万字）' },
          { value: 'conservative', label: '保守分段（10 分钟 / 8 千字）' },
          ...(chunkPreset === 'custom' ? [{ value: 'custom', label: '自定义', disabled: true }] : []),
        ]}
      />
    </label>
  )
  const engineeringFields = (
    <>
      {numberField('temperature', '温度', 0, 2, true, 0.1)}
      {numberField('max_output_tokens', '每次最大输出 Token', 256, 65536, true)}
      {numberField('chunk_seconds', '分段时长（秒）', 60, 3600)}
      {numberField('chunk_text_chars', '分段文本上限（字）', 1000, 60000)}
      {numberField('max_requests', 'HTTP 尝试总上限（含重试）', 1, 200)}
      {numberField('retry_attempts', '每请求最多尝试次数', 1, 3)}
      {!sourceLocked && numberField('service_unavailable_retry_attempts', '笔记遇到 HTTP 503 的最多尝试次数（含首次）', 1, 3)}
      {!sourceLocked && <small>重试会占用 HTTP 请求预算，也可能产生额外费用。</small>}
    </>
  )
  const priceSection = (
    <details className="generation-sub-details">
      <summary>费用估算价格</summary>
      <label className="generation-price-toggle">
        <input type="checkbox" checked={Boolean(price)} disabled={disabled} onChange={event => update({ price: event.target.checked ? { mode: 'tokens', currency: 'USD' } as GenerationPrice : undefined })} />
        自定义单价（用于估算）
      </label>
      {price && (
        <div className="generation-settings-grid">
          <label>计费方式<ChoiceSelect label="计费方式" value={price.mode} disabled={disabled} onChange={mode => updatePrice({ mode: mode as GenerationPrice['mode'] })} options={[{ value: 'tokens', label: '按 Token' }, { value: 'per_call', label: '按次' }]} /></label>
          <label>币种<ChoiceSelect label="币种" value={price.currency} disabled={disabled} onChange={currency => updatePrice({ currency: currency as GenerationPrice['currency'] })} options={[{ value: 'USD', label: 'USD' }, { value: 'CNY', label: 'CNY' }]} /></label>
          {(price.mode === 'per_call' ? [['per_call', '每次价格']] : [['input_per_million', '输入 / 百万 Token'], ['output_per_million', '输出 / 百万 Token'], ['cached_input_per_million', '缓存输入 / 百万 Token']]).map(([key, label]) => <label key={key}>{label}<input type="number" min={0} step="any" disabled={disabled} value={price[key as keyof GenerationPrice] ?? ''} placeholder="未知" onChange={event => updatePrice({ [key]: event.target.value === '' ? undefined : Number(event.target.value) })} /></label>)}
        </div>
      )}
    </details>
  )

  if (compactMode) {
    return (
      <div className="generation-settings-fields generation-settings-fields--compact">
        <div className="generation-settings-grid generation-settings-grid--compact">
          {reasoningField}
          {chunkPresetField}
          {!sourceLocked && <label>
            503 繁忙重试
            <ChoiceSelect label="HTTP 503 最多尝试次数（含首次）" disabled={disabled}
              value={String(value.service_unavailable_retry_attempts ?? value.retry_attempts ?? 3)}
              onChange={attempts => update({ service_unavailable_retry_attempts: Number(attempts) })}
              options={[3, 2, 1].map(n => ({ value: String(n), label: n + ' 次（含首次）' }))} />
          </label>}
        </div>
        {!sourceLocked && <small className="generation-details-muted">重试占用 HTTP 请求预算，可能额外计费。</small>}
      </div>
    )
  }

  return <div className="generation-settings-fields">
    <div className="generation-settings-grid">
      {reasoningField}
      {engineeringFields}
    </div>
    {sourceLocked && <p className="generation-details-muted">分段参数沿用所选来源。</p>}
    {priceSection}
  </div>
}
