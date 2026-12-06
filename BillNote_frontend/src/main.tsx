import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import RootLayout from './layouts/RootLayout.tsx'
import { getStudioToken, isTauriRuntime } from './utils/studioAuth'

function mountApp() {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <RootLayout>
        <App />
      </RootLayout>
    </StrictMode>,
  )
}

if (isTauriRuntime()) {
  void getStudioToken().finally(mountApp)
} else {
  mountApp()
}
