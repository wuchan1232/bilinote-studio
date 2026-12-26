import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import RootLayout from './layouts/RootLayout.tsx'
import { getStudioToken, isTauriRuntime } from './utils/studioAuth'
import RootErrorBoundary from './components/RootErrorBoundary'
import { pruneSingleEntryEditHistories } from './utils/noteEditHistory'

function mountApp() {
  pruneSingleEntryEditHistories()
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <RootErrorBoundary>
        <RootLayout>
          <App />
        </RootLayout>
      </RootErrorBoundary>
    </StrictMode>,
  )
}

if (isTauriRuntime()) {
  void getStudioToken().finally(mountApp)
} else {
  mountApp()
}
