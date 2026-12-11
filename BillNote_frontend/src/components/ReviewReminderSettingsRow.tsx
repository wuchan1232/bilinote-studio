import { useState } from 'react'
import { BellRing } from 'lucide-react'
import { Switch } from '@/components/ui/switch'
import { requestDesktopNotificationPermissionIfNeeded } from '@/utils/distillNotifications'
import {
  applyReminderSettingsChange,
  readReminderSettings,
  writeReminderSettings,
  type ReviewReminderSettings,
} from '@/utils/reviewReminder'

/** 复习本底部的每日提醒开关与时间。 */
export default function ReviewReminderSettingsRow() {
  const [settings, setSettings] = useState<ReviewReminderSettings>(() => readReminderSettings())

  const update = (patch: Partial<Pick<ReviewReminderSettings, 'enabled' | 'time'>>) => {
    const next = applyReminderSettingsChange(readReminderSettings(), patch, new Date())
    writeReminderSettings(next)
    setSettings(next)
    if (patch.enabled) requestDesktopNotificationPermissionIfNeeded()
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--surface-hairline)] pt-2.5 text-[11px] text-muted-foreground">
      <label className="flex items-center gap-2">
        <BellRing size={12} strokeWidth={1.7} aria-hidden="true" />
        <span>每日复习提醒</span>
        <Switch
          checked={settings.enabled}
          onCheckedChange={checked => update({ enabled: checked })}
          aria-label="每日复习提醒"
        />
      </label>
      <div className="flex items-center gap-2">
        <input
          type="time"
          value={settings.time}
          disabled={!settings.enabled}
          onChange={event => {
            if (event.target.value) update({ time: event.target.value })
          }}
          className="rounded-md border border-[var(--surface-hairline)] bg-[var(--surface-input)] px-1.5 py-0.5 text-[11px] text-foreground disabled:opacity-50"
          aria-label="提醒时间"
        />
        <span>{settings.enabled ? '有到期条目时提醒，需保持应用运行' : '关闭'}</span>
      </div>
    </div>
  )
}
