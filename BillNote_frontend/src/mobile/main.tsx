import { createRoot } from 'react-dom/client'
import { extractAndCleanPairingToken } from './api'
import MobileApp from './MobileApp'
import './mobile.css'

const token = extractAndCleanPairingToken(location.href, clean => history.replaceState(null, '', clean))
createRoot(document.getElementById('root')!).render(<MobileApp initialToken={token} />)
if (import.meta.env.PROD && window.isSecureContext && 'serviceWorker' in navigator) {
  void navigator.serviceWorker.register('./mobile-sw.js').catch(() => undefined)
}
