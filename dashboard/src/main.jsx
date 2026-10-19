import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import Desk from './Desk.jsx'
import Report from './Report.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {window.location.pathname.startsWith('/desk') ? <Desk /> : window.location.pathname.startsWith('/report') ? <Report /> : <App />}
  </StrictMode>,
)
