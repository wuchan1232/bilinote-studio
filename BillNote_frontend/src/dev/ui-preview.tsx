import { createRoot } from 'react-dom/client'
import request from '@/utils/request'
import RootLayout from '@/layouts/RootLayout'
import PreviewApp from './PreviewApp'
import './previewTestHooks'
import { getPreviewTasks, previewAdapter, previewDefaultModels, resetPreviewData, PREVIEW_DEFAULTS_KEY } from './previewMock'
import '@/index.css'
import { graphPreview, graphPreviewAdapter, loadGraphPreview } from './graphPreviewAdapter'
import { setChatStreamTransport } from '@/services/chatStream'
import { messageOrganizerSession, setOrganizerStreamTransport } from '@/services/organizer'
import { previewChatStream } from './previewChatStream'
import { upgradePreview, upgradePreviewAdapter, loadUpgradePreview, upgradeChatStream } from './upgradePreviewAdapter'
import { distillationPreview, distillationPreviewAdapter, loadDistillationPreview } from './distillationPreviewAdapter'
import { generationUsagePreview, generationUsagePreviewAdapter, loadGenerationUsagePreview } from './generationUsagePreviewAdapter'
import { desktopExperiencePreview, desktopExperiencePreviewAdapter, loadDesktopExperiencePreview } from './desktopExperiencePreview'
import { setCustomJobStreamConnector } from '@/services/jobs'
import { createPreviewJobStreamConnector } from './previewJobsMock'

// This entry is never imported by main.tsx. All API requests use synthetic local data.
const useSyntheticPreviewAdapter = !desktopExperiencePreview && !generationUsagePreview && !distillationPreview && !upgradePreview && !graphPreview
request.defaults.adapter = desktopExperiencePreview ? desktopExperiencePreviewAdapter : generationUsagePreview ? generationUsagePreviewAdapter : distillationPreview ? distillationPreviewAdapter : upgradePreview ? upgradePreviewAdapter : graphPreview ? graphPreviewAdapter : previewAdapter
if (useSyntheticPreviewAdapter) {
  setCustomJobStreamConnector(createPreviewJobStreamConnector())
}
setChatStreamTransport(upgradePreview ? upgradeChatStream : graphPreview ? async () => { throw new Error('此环境只验证整理流程，请返回交互预览试用阅读聊天') } : previewChatStream)
if (useSyntheticPreviewAdapter) {
  setOrganizerStreamTransport(async (sessionId, body) => {
    const session = await messageOrganizerSession(sessionId, body)
    const lastText = [...session.history].reverse().find(item => item.role === 'assistant')?.content || ''
    const encoder = new TextEncoder()
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: 'meta', session_id: sessionId })}\n\n`))
        if (lastText) controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: 'delta', text: lastText })}\n\n`))
        controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: 'done', session })}\n\n`))
        controller.close()
      },
    })
    return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
  })
}
const { useTaskStore } = await import('@/store/taskStore')
await useTaskStore.persist.rehydrate()
let tasks = getPreviewTasks()
let startupError = ''
if (desktopExperiencePreview) {
  try { tasks = await loadDesktopExperiencePreview() }
  catch (error) { startupError = error instanceof Error ? error.message : '电脑版隔离验收服务未就绪'; tasks = [] }
}
if (generationUsagePreview) {
  try { tasks = await loadGenerationUsagePreview() }
  catch (error) { startupError = error instanceof Error ? error.message : '用量测试服务未就绪'; tasks = [] }
}
if (distillationPreview) {
  try { tasks = await loadDistillationPreview() }
  catch (error) { startupError = error instanceof Error ? error.message : '隔离验收服务连接失败'; tasks = [] }
}
if (upgradePreview) {
  try { tasks = await loadUpgradePreview() }
  catch (error) { startupError = error instanceof Error ? error.message : '隔离验收服务连接失败'; tasks = [] }
}
if (graphPreview) {
  try { tasks = await loadGraphPreview() }
  catch (error) { startupError = error instanceof Error ? error.message : '独立测试服务连接失败'; tasks = [] }
}
const currentTaskId = useTaskStore.getState().currentTaskId
useTaskStore.setState({ tasks, currentTaskId: tasks.some(task => task.id === currentTaskId) ? currentTaskId : tasks.find(task => task.status === 'SUCCESS' && !task.archived_at)?.id || null })
const { usePurposeModelStore } = await import('@/store/purposeModelStore')
await usePurposeModelStore.persist.rehydrate()
if (!localStorage.getItem(PREVIEW_DEFAULTS_KEY)) {
  usePurposeModelStore.setState({ defaults: previewDefaultModels })
  localStorage.setItem(PREVIEW_DEFAULTS_KEY, '1')
}
const { useFolderStore } = await import('@/store/folderStore')
if (desktopExperiencePreview) Object.defineProperty(window, '__desktopExperience', {
  value: { tasks: useTaskStore, folders: useFolderStore, request }, configurable: true,
})
useFolderStore.getState().selectFolder(localStorage.getItem('bilinote-selected-folder') || 'all')
window.addEventListener('bilinote-preview-reset', () => {
  void resetPreviewData(async () => {
    const { useReadingAssistantStore } = await import('@/store/readingAssistantStore')
    await Promise.all([useReadingAssistantStore.persist.clearStorage(), useTaskStore.persist.clearStorage()])
  }).catch(error => { console.error('重置预览失败', error); window.alert('预览数据未能完全重置，请稍后重试。') })
})
createRoot(document.getElementById('root')!).render(<RootLayout previewWindow={new URLSearchParams(location.search).get("titlebar") === "1"}>{startupError ? <main className="p-10"><h1 className="text-xl">整理助手测试服务尚未就绪</h1><p className="my-4">{startupError}</p><p className="my-4">此页面只连接独立的示例服务，不会转接正式安装。</p><button className="rounded border px-4 py-2" onClick={() => location.reload()}>重新连接</button><a className="ml-4 underline" href="/ui-preview.html#/organizer">返回交互模拟</a></main> : <PreviewApp />}</RootLayout>)
