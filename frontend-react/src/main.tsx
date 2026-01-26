import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'

// Global styles
import './shared/styles/global.css'
import './shared/styles/animations.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
