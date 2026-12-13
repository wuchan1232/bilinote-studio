import { isTauriRuntime } from '@/utils/studioAuth'
import {
  APP_UPDATE_PROGRESS_EVENT,
  type AppUpdateProgress,
  type NativeUpdateInfo,
} from '@/utils/appUpdater'

/** 只有带签名公钥打包的桌面版才启用应用内更新；网页和开发版返回 false。 */
export async function isAppUpdaterConfigured(): Promise<boolean> {
  if (!isTauriRuntime()) return false
  try {
    const { invoke } = await import('@tauri-apps/api/core')
    return (await invoke<boolean>('app_updater_configured')) === true
  } catch {
    return false
  }
}

export async function checkNativeAppUpdate(): Promise<NativeUpdateInfo> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<NativeUpdateInfo>('check_app_update')
}

/** 下载并安装；Windows 上成功后应用会退出并由安装程序重新打开，所以通常不会返回。 */
export async function installNativeAppUpdate(
  version: string,
  onProgress: (progress: AppUpdateProgress) => void,
): Promise<void> {
  const [{ invoke }, { listen }] = await Promise.all([
    import('@tauri-apps/api/core'),
    import('@tauri-apps/api/event'),
  ])
  const unlisten = await listen<AppUpdateProgress>(APP_UPDATE_PROGRESS_EVENT, event => onProgress(event.payload))
  try {
    await invoke('install_app_update', { version })
  } finally {
    unlisten()
  }
}
