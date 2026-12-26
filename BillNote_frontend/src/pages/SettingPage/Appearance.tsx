import { useTheme } from 'next-themes'
import { useState } from 'react'
import ChoiceSelect from '@/components/ChoiceSelect'
import { Switch } from '@/components/ui/switch'
import { useAccentStore } from '@/store/accentStore'
import { ThemeModePicker, AccentColorPicker } from '@/components/AppearanceControls'
import { useInterfaceStore } from '@/store/interfaceStore'

export default function Appearance() {
  const { resolvedTheme, setTheme } = useTheme()
  const setAccent = useAccentStore(state => state.setAccent)
  const preferences = useInterfaceStore()
  const [reset, setReset] = useState(false)
  return <article className="settings-page">
    <header className="settings-page-header"><h1>外观</h1></header>
    <h2 className="settings-section-title">视觉风格</h2>
    <section className="settings-card">
      <div className="settings-row" data-setting-target="appearance-theme"><div><h2>模式</h2></div><ThemeModePicker /></div>
      <div className="settings-row" data-setting-target="appearance-accent"><div><h2>强调色</h2><p>用于重点标记、批注与思维导图</p></div><AccentColorPicker /></div>
      <div className="settings-row" data-setting-target="appearance-font"><div><h2>字体</h2></div><ChoiceSelect label="界面字体" value={preferences.font} onChange={value => preferences.update({font:value as typeof preferences.font})} options={[{value:'system',label:'系统'},{value:'yahei',label:'微软雅黑'},{value:'segoe',label:'Segoe UI'}]} /></div>
      <div className="settings-row"><div><h2>背景</h2></div><span className="settings-color-value"><i className="surface-sample" />{resolvedTheme === 'dark' ? '#191A1D' : resolvedTheme === 'warm' ? '#FAF8F1' : '#FFFFFF'}</span></div>
    </section>
    <div className="settings-section-header"><h2 className="settings-section-title">排版与动效</h2><button type="button" onClick={() => { preferences.resetAppearance(); setTheme('system'); setAccent('slate'); setReset(true) }}>重置外观</button></div>
    {reset && <p className="settings-footnote" role="status">已恢复默认外观。</p>}
    <section className="settings-card">
      <div className="settings-row" data-setting-target="appearance-font-size"><div><h2>界面字号</h2></div><ChoiceSelect label="界面字号" value={String(preferences.fontSize)} onChange={value => preferences.update({fontSize:Number(value)})} options={[12,13,14,15,16,18].map(size => ({value:String(size),label:`${size} px`}))} /></div>
      <div className="settings-row"><div><h2>代码字号</h2></div><ChoiceSelect label="代码字号" value={String(preferences.codeSize)} onChange={value => preferences.update({codeSize:Number(value)})} options={[11,12,13,14,15,16,18].map(size => ({value:String(size),label:`${size} px`}))} /></div>
      <div className="settings-row" data-setting-target="appearance-reduced-motion"><div><h2>减少动态效果</h2></div><Switch aria-label="减少动态效果" checked={preferences.reducedMotion} onCheckedChange={value => preferences.update({reducedMotion:value})} /></div>
    </section>
  </article>
}
